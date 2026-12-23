"""Report review: issued drafts, their reviews, and when a final can be issued.

The report's counterpart of finding peer review (utils/peer_review.py).
Admin-configurable via the AuthSetting KV table:
  - REPORT_REVIEW_REQUIRED      "true"/"false"  (default false)
  - REPORT_REVIEW_MIN_APPROVALS integer string  (default 1)

An issued version is a DRAFT or the FINAL document
(``EngagementReport.issue_status``). Engagement members who can issue
reports (``report_generate``) and can open them (``evidence_view``) review the engagement's latest issued draft:
APPROVED or CHANGES_REQUESTED (``ReportReview``), never their own (whoever
generated or issued it: the two-person rule). When review is required, a
final can only be issued while the latest issued version is a draft with
MIN_APPROVALS approvals and no reviewer asking for changes; the final
records that draft and its approvals. When it isn't, a final can be issued
at any time and still records the draft it followed, with whatever
approvals it had.

Only the latest issued version can be reviewed: once another version is
issued after a draft, its reviews are the record of what happened and no
longer change. Helpers don't commit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.engagement_report import ISSUE_DRAFT, ISSUE_FINAL, EngagementReport

REQUIRED_KEY = "REPORT_REVIEW_REQUIRED"
MIN_APPROVALS_KEY = "REPORT_REVIEW_MIN_APPROVALS"
_DEFAULT_MIN = 1

APPROVED = "APPROVED"
CHANGES_REQUESTED = "CHANGES_REQUESTED"
VERDICTS = (APPROVED, CHANGES_REQUESTED)


async def get_report_review_config(db: AsyncSession) -> tuple[bool, int]:
    """(required, min_approvals). Robust to unset or garbage values."""
    from models.auth_settings import AuthSetting
    rows = (await db.execute(
        select(AuthSetting).where(AuthSetting.key.in_([REQUIRED_KEY, MIN_APPROVALS_KEY]))
    )).scalars().all()
    vals = {r.key: (r.value or "") for r in rows}
    required = str(vals.get(REQUIRED_KEY, "")).strip().lower() == "true"
    try:
        min_approvals = int(str(vals.get(MIN_APPROVALS_KEY, "")).strip())
    except (TypeError, ValueError):
        min_approvals = _DEFAULT_MIN
    return required, max(1, min(min_approvals, 20))


def report_authors(report: EngagementReport) -> set[str]:
    """Who can't review it: whoever generated (or uploaded) it and whoever issued it."""
    return {u for u in (report.created_by, report.issued_by) if u}


async def latest_issued(db: AsyncSession, engagement_id: str) -> Optional[EngagementReport]:
    """The engagement's most recently issued report, or None."""
    return (await db.execute(
        select(EngagementReport)
        .where(EngagementReport.engagement_id == engagement_id, EngagementReport.issued_at.is_not(None))
        .order_by(EngagementReport.issued_at.desc(), EngagementReport.id.desc())
        .limit(1)
    )).scalar_one_or_none()


async def reviews_of(db: AsyncSession, report_ids) -> dict[str, list]:
    """{report id: [(ReportReview, User or None)]}, oldest verdict first."""
    from models.report_review import ReportReview
    from models.user import User
    ids = [i for i in report_ids if i]
    out: dict[str, list] = {i: [] for i in ids}
    if not ids:
        return out
    rows = (await db.execute(
        select(ReportReview, User).outerjoin(User, User.id == ReportReview.reviewer_id)
        .where(ReportReview.report_id.in_(ids))
        .order_by(ReportReview.updated_at, ReportReview.id)
    )).all()
    for rv, user in rows:
        out.setdefault(rv.report_id, []).append((rv, user))
    return out


def tally(report: EngagementReport, reviews: list) -> tuple[list, int]:
    """(approving (review, user) pairs, changes requested) for ``report``,
    leaving out any verdict of its own authors (there shouldn't be one)."""
    authors = report_authors(report)
    counted = [(rv, u) for rv, u in reviews if rv.reviewer_id not in authors]
    return ([p for p in counted if p[0].status == APPROVED],
            sum(1 for rv, _ in counted if rv.status == CHANGES_REQUESTED))


def _name(user, fallback: str = "") -> str:
    if user is None:
        return fallback
    return user.full_name or user.username or fallback


def approvals_snapshot(approving: list) -> list[dict]:
    """The approvals a final records: [{reviewer_id, name, at}]."""
    return [{"reviewer_id": rv.reviewer_id, "name": _name(u, "Deleted user"),
             "at": rv.updated_at.isoformat() if rv.updated_at else None} for rv, u in approving]


@dataclass
class FinalGate:
    """Whether a final version can be issued now, and why not."""
    required: bool
    min_approvals: int
    # The engagement's latest issued version when it is a draft: what a
    # final issued now follows (and is approved from).
    draft: Optional[EngagementReport] = None
    approving: list = field(default_factory=list)
    changes_requested: int = 0
    allowed: bool = True
    reason: Optional[str] = None


def _draft_name(report: EngagementReport) -> str:
    v = (report.version or "").strip()
    if v:
        return f"draft {'v' + v if v[:1].isdigit() else v}"
    return f"draft “{report.label}”" if report.label else "the latest issued draft"


async def final_gate(db: AsyncSession, engagement_id: str) -> FinalGate:
    required, min_approvals = await get_report_review_config(db)
    gate = FinalGate(required=required, min_approvals=min_approvals)
    latest = await latest_issued(db, engagement_id)
    if latest is not None and latest.issue_status == ISSUE_DRAFT:
        gate.draft = latest
        gate.approving, gate.changes_requested = tally(latest, (await reviews_of(db, [latest.id]))[latest.id])
    if not required:
        return gate
    if gate.draft is None:
        gate.allowed = False
        gate.reason = ("Report review is required: issue this version as a draft first and have it reviewed"
                       + (" (the latest issued version is already final)." if latest is not None else "."))
    elif gate.changes_requested:
        n = gate.changes_requested
        gate.allowed = False
        gate.reason = (f"Report review is required: {n} reviewer{'s' if n != 1 else ''} asked for changes on "
                       f"{_draft_name(gate.draft)}. Issue a new draft with the changes, or ask "
                       f"{'them' if n != 1 else 'the reviewer'} to approve it.")
    elif len(gate.approving) < min_approvals:
        gate.allowed = False
        gate.reason = (f"Report review is required: {_draft_name(gate.draft)} has {len(gate.approving)} of "
                       f"{min_approvals} required approval{'s' if min_approvals != 1 else ''}.")
    return gate


async def can_review(user, engagement_id: str, db: AsyncSession) -> bool:
    """Who may submit a review: those who can issue the engagement's reports
    (``report_generate``; write permission, so read-only roles can't) and
    open them (``evidence_view``), so nobody approves a file they can't read."""
    from auth.rbac import has_engagement_perm
    from models.permission import Permission
    return (await has_engagement_perm(user, engagement_id, Permission.REPORT_GENERATE, db)
            and await has_engagement_perm(user, engagement_id, Permission.EVIDENCE_VIEW, db))


FINALIZE_REASON = ("Issuing a final version needs the report_finalize permission on this engagement "
                   "(team leads and admins have it).")


async def can_finalize(user, engagement_id: str, db: AsyncSession) -> bool:
    """Who may issue a final version: ``report_finalize`` (team leads and
    admins through their role; an admin can grant it to an engagement role)."""
    from auth.rbac import has_engagement_perm
    from models.permission import Permission
    return await has_engagement_perm(user, engagement_id, Permission.REPORT_FINALIZE, db)


def review_block_reason(report: EngagementReport, latest: Optional[EngagementReport], user_id: str) -> Optional[str]:
    """Why ``user_id`` can't review ``report`` now (None: they can)."""
    if report.issued_at is None or report.issue_status != ISSUE_DRAFT:
        return "Only an issued draft can be reviewed."
    if latest is None or latest.id != report.id:
        return "A newer version has been issued since this draft: its reviews are closed."
    if user_id in report_authors(report):
        return "You generated or issued this draft, so you can't review it. Someone else must."
    return None


async def notify_draft_reviewers(db: AsyncSession, report: EngagementReport, actor, name: str) -> int:
    """A draft was issued while review is required: tell who can review it,
    the engagement's active members who can issue reports, minus its
    authors. Returns how many were notified."""
    from models.associations import EngagementAssignment
    from models.user import User
    from utils.collaboration import create_notification
    from utils.deep_links import resource_link
    members = (await db.execute(
        select(User).join(EngagementAssignment, EngagementAssignment.user_id == User.id)
        .where(EngagementAssignment.engagement_id == report.engagement_id, User.is_active.is_(True))
    )).scalars().unique().all()
    skip = report_authors(report) | {actor.id}
    sent = 0
    for user in members:
        if user.id in skip or not await can_review(user, report.engagement_id, db):
            continue
        await create_notification(
            db=db, user_id=user.id, event_type="report_review_requested",
            title=f"Report review requested: {name}"[:255],
            message=f"{_name(actor)} issued it as a draft for review.",
            link=resource_link("engagement_report", report.id, report.engagement_id),
            actor_id=actor.id, engagement_id=report.engagement_id,
        )
        sent += 1
    return sent


async def notify_reviewed(db: AsyncSession, report: EngagementReport, actor, verdict: str, name: str) -> None:
    """Tell the draft's issuer someone reviewed it."""
    if not report.issued_by or report.issued_by == actor.id:
        return
    from utils.collaboration import create_notification
    from utils.deep_links import resource_link
    what = "approved" if verdict == APPROVED else "asked for changes on"
    await create_notification(
        db=db, user_id=report.issued_by, event_type="report_reviewed",
        title=f"Report {'approved' if verdict == APPROVED else 'changes requested'}: {name}"[:255],
        message=f"{_name(actor)} {what} the draft you issued.",
        link=resource_link("engagement_report", report.id, report.engagement_id),
        actor_id=actor.id, engagement_id=report.engagement_id,
    )


def status_label(status: Optional[str]) -> str:
    return {ISSUE_DRAFT: "Draft", ISSUE_FINAL: "Final"}.get(status or "", "")
