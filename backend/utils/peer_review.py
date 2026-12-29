"""Peer-review policy for findings.

Admin-configurable via the AuthSetting KV table:
  - PEER_REVIEW_REQUIRED     "true"/"false"  (default false)
  - PEER_REVIEW_MIN_APPROVALS integer string (default 2)

When required, a finding needs at least MIN_APPROVALS distinct APPROVED reviews
from users other than its author before it can transition to VERIFIED.
"""
from fastapi import HTTPException, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from utils.deep_links import resource_link

REQUIRED_KEY = "PEER_REVIEW_REQUIRED"
MIN_APPROVALS_KEY = "PEER_REVIEW_MIN_APPROVALS"
_DEFAULT_MIN = 2


async def get_peer_review_config(db: AsyncSession) -> tuple[bool, int]:
    """Return (required, min_approvals). Robust to unset/garbage values."""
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
    min_approvals = max(1, min(min_approvals, 20))
    return required, min_approvals


async def count_finding_approvals(db: AsyncSession, finding_id: str, exclude_user_id: str | None) -> int:
    """Distinct users who APPROVED this finding, excluding the author."""
    from models.finding_review import FindingReview
    q = select(func.count(func.distinct(FindingReview.reviewer_id))).where(
        FindingReview.finding_id == finding_id,
        FindingReview.status == "APPROVED",
    )
    if exclude_user_id:
        q = q.where(FindingReview.reviewer_id != exclude_user_id)
    return int((await db.execute(q)).scalar() or 0)


async def assert_finding_verifiable(db: AsyncSession, finding) -> None:
    """Raise 409 if peer review is required and this finding lacks enough
    non-author approvals to be marked VERIFIED. No-op when review isn't required.
    Applies to everyone — the point is to gate the verify action itself."""
    required, min_approvals = await get_peer_review_config(db)
    if not required:
        return
    approvals = await count_finding_approvals(db, finding.id, finding.created_by)
    if approvals < min_approvals:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Peer review required: this finding has {approvals} of "
                f"{min_approvals} required peer approval(s). Ask other operators "
                f"to review it before marking it VERIFIED."
            ),
        )


# Fields a peer review vouches for. Links (assets, tags, techniques) and
# status/markings are left out: the edit form resends them on every save.
REVIEWED_FIELDS = frozenset({
    "title", "category", "description", "severity", "impact", "technical_details",
    "steps_to_reproduce", "mitigations", "fix_verification", "references", "cvss_score", "cvss_vector",
    "score_model", "score_inputs",
})


async def withdraw_approvals_if_reviewed_changed(db: AsyncSession, finding_id: str, changed_fields) -> int:
    """An approval vouches for the content the reviewer saw. Editing what
    they judged withdraws it, or "N peer approvals" would cover text nobody
    reviewed. CHANGES_REQUESTED verdicts are kept as the record. Shared by
    the update, version-restore and live-edit save paths; doesn't commit."""
    if not REVIEWED_FIELDS.intersection(changed_fields):
        return 0
    from sqlalchemy import delete
    from models.finding_review import FindingReview
    res = await db.execute(delete(FindingReview).where(
        FindingReview.finding_id == finding_id, FindingReview.status == "APPROVED"))
    return res.rowcount or 0


async def notify_finding_reviewers(db: AsyncSession, finding, actor, status_label: str) -> int:
    """A finding entered a ``notify_reviewers`` status: tell who can review it,
    i.e. the engagement's members who can view findings (what
    ``POST /findings/{id}/reviews`` lets in), minus the actor and the author
    (who can't review their own). Returns how many were notified."""
    from auth.rbac import has_engagement_perm, writes_every_engagement
    from models.associations import EngagementAssignment
    from models.permission import Permission
    from auth.permissions import is_auditor
    from models.user import User, UserRole
    from utils.collaboration import create_notification
    members = (await db.execute(
        select(User).join(EngagementAssignment, EngagementAssignment.user_id == User.id)
        .where(EngagementAssignment.engagement_id == finding.engagement_id, User.is_active.is_(True))
    )).scalars().unique().all()
    sent = 0
    for user in members:
        if user.id in (actor.id, finding.created_by):
            continue
        # Who /reviews accepts: the write bypass, else finding_view on this
        # engagement (a read-only admin can't submit a review).
        if not (writes_every_engagement(user) or (
                not is_auditor(user) and user.role != UserRole.READ_ONLY
                and await has_engagement_perm(user, finding.engagement_id, Permission.FINDING_VIEW, db))):
            continue
        await create_notification(
            db=db, user_id=user.id, event_type="finding_review_requested",
            title=f"Review requested: {finding.title}",
            message=f"{actor.full_name or actor.username} moved it to {status_label}.",
            link=resource_link("finding", finding.id, finding.engagement_id),
            actor_id=actor.id, engagement_id=finding.engagement_id,
        )
        sent += 1
    return sent
