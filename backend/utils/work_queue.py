"""Cross-engagement work views: the remediation queue, an asset's "seen
before" list and the caller's own queue.

Every query is scoped with ``auth.rbac.scope_filter`` (the list form of the
per-record gates: role bypass, else the permission through the caller's role
on the engagement, else the view-all tier), one clause per permission the
data needs, so a row the caller couldn't open on its own never shows here
and nothing is said about the ones left out (no "and N more").

Remediation numbers use the client-analytics definitions
(utils/client_analytics, utils/status_roles): counted = status not
*excluded*; open = counted and not *resolved*; remediation % = *fixed* ÷
counted; ageing from created_at.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Optional

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.rbac import scope_filter
from models.permission import Permission
from utils import status_roles
from utils.timeutil import utcnow

#: Items per group in the personal queue.
MY_QUEUE_TOP = 5
#: How far ahead "ending soon" looks (days, today included).
ENDING_WITHIN_DAYS = 7
#: Most "seen before" engagements listed.
SEEN_BEFORE_MAX = 50


def _scoped(query, user, column, *perms):
    for perm in perms:
        clause = scope_filter(user, column, perm)
        if clause is not None:
            query = query.where(clause)
    return query


async def _ids_with(db: AsyncSession, user, ids, perm) -> set[str]:
    """The ids among ``ids`` (engagement ids) where the caller holds ``perm``."""
    from models.engagement import Engagement
    ids = list(ids)
    if not ids:
        return set()
    clause = scope_filter(user, Engagement.id, perm)
    if clause is None:
        return set(ids)
    return set((await db.execute(select(Engagement.id).where(Engagement.id.in_(ids), clause))).scalars())


def _value(v):
    return getattr(v, "value", v)


# ── Remediation queue ───────────────────────────────────────────────────

async def remediation_queue(db: AsyncSession, user) -> list[dict]:
    """One row per engagement the caller can view (engagement_view) and whose
    findings they can view (finding_view) that has findings. Three queries
    whatever the number of engagements."""
    from models.cleanup_artifact import CleanupArtifact
    from models.engagement import Engagement
    from models.finding import Finding, Severity

    statuses = await status_roles.finding_statuses(db)
    excluded = sorted(statuses.excluded)
    resolved = sorted(statuses.resolved)
    fixed = sorted(statuses.fixed)

    counted = Finding.status.not_in(excluded) if excluded else Finding.status.is_not(None)
    is_open = and_(counted, Finding.status.not_in(resolved)) if resolved else counted

    def n(cond):
        return func.count(case((cond, Finding.id)))

    agg = (
        select(
            Finding.engagement_id.label("engagement_id"),
            func.count(Finding.id).label("total"),
            n(counted).label("counted"),
            n(and_(counted, Finding.status.in_(fixed))).label("fixed"),
            n(is_open).label("open"),
            n(and_(is_open, Finding.severity == Severity.CRITICAL)).label("open_critical"),
            n(and_(is_open, Finding.severity == Severity.HIGH)).label("open_high"),
            func.min(case((is_open, Finding.created_at))).label("oldest_open"),
        )
        .group_by(Finding.engagement_id)
    )
    agg = _scoped(agg, user, Finding.engagement_id, Permission.ENGAGEMENT_VIEW, Permission.FINDING_VIEW)
    agg = agg.subquery()

    rows = (await db.execute(
        select(Engagement.id, Engagement.name, Engagement.client_name, Engagement.status,
               Engagement.start_date, Engagement.end_date, agg)
        .join(agg, agg.c.engagement_id == Engagement.id)
        .order_by(Engagement.name, Engagement.id)
    )).all()
    ids = [r.id for r in rows]

    # Cleanup: counted only where the caller may view cleanup artifacts.
    cleanup_ok = await _ids_with(db, user, ids, Permission.CLEANUP_VIEW)
    pending: dict[str, int] = {}
    if cleanup_ok:
        pending = dict((await db.execute(
            select(CleanupArtifact.engagement_id, func.count(CleanupArtifact.id))
            .where(CleanupArtifact.engagement_id.in_(sorted(cleanup_ok)),
                   CleanupArtifact.status.in_(list(status_roles.CLEANUP_OUTSTANDING)))
            .group_by(CleanupArtifact.engagement_id)
        )).all())

    now = utcnow()
    out = []
    for r in rows:
        oldest = r.oldest_open
        out.append({
            "engagement_id": r.id,
            "engagement_name": r.name,
            "client_name": r.client_name,
            "status": _value(r.status),
            "start_date": r.start_date,
            "end_date": r.end_date,
            "total_findings": r.total,
            "counted_findings": r.counted,
            "fixed_findings": r.fixed,
            "open_findings": r.open,
            "remediation_pct": round(r.fixed / r.counted * 100, 1) if r.counted else None,
            "open_critical": r.open_critical,
            "open_high": r.open_high,
            "pending_cleanup": pending.get(r.id, 0) if r.id in cleanup_ok else None,
            "oldest_open_days": max(int((now - oldest).total_seconds() // 86400), 0) if oldest else None,
            "oldest_open_created_at": oldest,
        })
    return out


# ── Seen before ─────────────────────────────────────────────────────────

async def seen_before(db: AsyncSession, user, asset) -> tuple[str, list[dict], int]:
    """The other engagements with an asset of the same identifier, matched on
    ``utils.asset_identity.identifier_key`` (trimmed, lowercased: the import
    duplicate check and the per-engagement unique index use the same form).
    Only engagements where the caller holds engagement_view and asset_view;
    the finding count additionally needs finding_view there (else None).
    Returns the key, the newest SEEN_BEFORE_MAX rows and how many match in
    all (so a cut-off list says so)."""
    from models.asset import Asset
    from models.associations import FindingAsset
    from models.engagement import Engagement
    from models.finding import Finding
    from utils.asset_identity import identifier_key

    key = identifier_key(asset.identifier)
    if not key:
        return key, [], 0
    q = (
        select(Asset.id, Asset.name, Asset.identifier, Asset.is_pwned,
               Engagement.id.label("engagement_id"), Engagement.name.label("engagement_name"),
               Engagement.client_name, Engagement.status, Engagement.start_date, Engagement.end_date,
               func.count().over().label("total"))
        .join(Engagement, Engagement.id == Asset.engagement_id)
        # The same expression as uq_assets_engagement_identifier_ci.
        .where(func.lower(func.btrim(Asset.identifier)) == key,
               Asset.engagement_id != asset.engagement_id)
    )
    q = _scoped(q, user, Asset.engagement_id, Permission.ENGAGEMENT_VIEW, Permission.ASSET_VIEW)
    rows = (await db.execute(
        q.order_by(Engagement.start_date.desc().nullslast(), Engagement.created_at.desc(), Engagement.id)
        .limit(SEEN_BEFORE_MAX)
    )).all()

    findings_ok = await _ids_with(db, user, {r.engagement_id for r in rows}, Permission.FINDING_VIEW)
    counts: dict[str, int] = {}
    countable = [r.id for r in rows if r.engagement_id in findings_ok]
    if countable:
        statuses = await status_roles.finding_statuses(db)
        excluded = sorted(statuses.excluded)
        cq = (select(FindingAsset.asset_id, func.count(func.distinct(Finding.id)))
              .join(Finding, Finding.id == FindingAsset.finding_id)
              .where(FindingAsset.asset_id.in_(countable))
              .group_by(FindingAsset.asset_id))
        if excluded:
            cq = cq.where(Finding.status.not_in(excluded))
        counts = dict((await db.execute(cq)).all())

    return key, [{
        "asset_id": r.id,
        "asset_name": r.name,
        "identifier": r.identifier,
        "is_pwned": bool(r.is_pwned),
        "engagement_id": r.engagement_id,
        "engagement_name": r.engagement_name,
        "client_name": r.client_name,
        "engagement_status": _value(r.status),
        "start_date": r.start_date,
        "end_date": r.end_date,
        "finding_count": counts.get(r.id, 0) if r.engagement_id in findings_ok else None,
    } for r in rows], (rows[0].total if rows else 0)


# ── My queue ────────────────────────────────────────────────────────────

def _group(rows, make) -> dict:
    """Rows carry ``total`` (a count() over() window): the group's size."""
    return {"total": rows[0].total if rows else 0, "items": [make(r) for r in rows]}


async def _reviews(db: AsyncSession, user) -> dict:
    """Findings in a ``notify_reviewers`` status that this user would be
    notified about (utils.peer_review.notify_finding_reviewers): engagements
    they're a member of, where /findings/{id}/reviews lets them submit (the
    write bypass, else finding_view; never the read-only admin), not their
    own. A finding they've approved, or answered since it entered the
    status, isn't waiting on them."""
    from auth.permissions import is_auditor
    from auth.rbac import writes_every_engagement
    from models.associations import EngagementAssignment
    from models.engagement import Engagement
    from models.finding import Finding
    from models.finding_review import FindingReview
    from utils.deep_links import resource_link

    statuses = await status_roles.finding_statuses(db)
    keys = sorted(statuses.with_role("notify_reviewers"))
    if not keys or is_auditor(user):
        return {"total": 0, "items": []}
    entered = func.coalesce(Finding.status_changed_at, Finding.created_at)
    answered = exists(select(1).where(
        FindingReview.finding_id == Finding.id,
        FindingReview.reviewer_id == user.id,
        or_(FindingReview.status == "APPROVED", FindingReview.updated_at >= entered),
    ))
    q = (
        select(Finding.id, Finding.title, Finding.severity, Finding.status, Finding.engagement_id,
               Engagement.name.label("engagement_name"), entered.label("entered"),
               func.count().over().label("total"))
        .join(Engagement, Engagement.id == Finding.engagement_id)
        .join(EngagementAssignment, and_(EngagementAssignment.engagement_id == Finding.engagement_id,
                                         EngagementAssignment.user_id == user.id))
        .where(Finding.status.in_(keys),
               or_(Finding.created_by.is_(None), Finding.created_by != user.id),
               ~answered)
    )
    if not writes_every_engagement(user):
        q = _scoped(q, user, Finding.engagement_id, Permission.FINDING_VIEW)
    rows = (await db.execute(q.order_by(entered.asc(), Finding.id).limit(MY_QUEUE_TOP))).all()
    return _group(rows, lambda r: {
        "id": r.id, "title": r.title, "subtitle": r.engagement_name,
        "link": resource_link("finding", r.id, r.engagement_id),
        "severity": _value(r.severity), "status_label": statuses.label(r.status), "at": r.entered,
    })


async def _mentions(db: AsyncSession, user) -> dict:
    """The caller's unread mention notifications; one about an engagement
    they can no longer view is left out."""
    from models.notification import Notification
    q = (
        select(Notification.id, Notification.title, Notification.message, Notification.link,
               Notification.created_at, func.count().over().label("total"))
        .where(Notification.user_id == user.id, Notification.event_type == "mention",
               Notification.is_read.is_(False))
    )
    clause = scope_filter(user, Notification.engagement_id, Permission.ENGAGEMENT_VIEW)
    if clause is not None:
        q = q.where(or_(Notification.engagement_id.is_(None), clause))
    rows = (await db.execute(q.order_by(Notification.created_at.desc(), Notification.id)
                             .limit(MY_QUEUE_TOP))).all()
    return _group(rows, lambda r: {
        "id": r.id, "title": r.title, "link": r.link, "at": r.created_at,
        "subtitle": (r.message or "")[:200] or None,
    })


async def _ending_soon(db: AsyncSession, user) -> dict:
    """Engagements the caller is assigned to (and can view) that end within
    the next ENDING_WITHIN_DAYS days, today included; completed ones aren't
    ending any more."""
    from models.associations import EngagementAssignment
    from models.engagement import Engagement
    today = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    q = (
        select(Engagement.id, Engagement.name, Engagement.client_name, Engagement.end_date,
               func.count().over().label("total"))
        .join(EngagementAssignment, and_(EngagementAssignment.engagement_id == Engagement.id,
                                         EngagementAssignment.user_id == user.id))
        .where(Engagement.end_date >= today,
               Engagement.end_date < today + timedelta(days=ENDING_WITHIN_DAYS + 1),
               Engagement.status != status_roles.ENGAGEMENT_TERMINAL)
    )
    q = _scoped(q, user, Engagement.id, Permission.ENGAGEMENT_VIEW)
    rows = (await db.execute(q.order_by(Engagement.end_date.asc(), Engagement.id).limit(MY_QUEUE_TOP))).all()
    return _group(rows, lambda r: {
        "id": r.id, "title": r.name, "subtitle": r.client_name,
        "link": f"/engagements/{r.id}", "due": r.end_date,
    })


async def _template_reviews(db: AsyncSession, user) -> Optional[dict]:
    """Submitted templates / runbooks waiting in a library the caller curates
    (its manage permission: who /approve lets publish, who notify_curators
    tells), other than their own submissions. None when they curate none."""
    from auth.permissions import has_global_permission
    from models.finding_template import FindingTemplate
    from models.runbook import Runbook
    from models.template_status import TemplateStatus
    from models.testcase_template import TestCaseTemplate
    from utils.template_workflow import library_link

    libraries = (
        ("finding", FindingTemplate, FindingTemplate.title, Permission.MANAGE_FINDING_TEMPLATES),
        ("testcase", TestCaseTemplate, TestCaseTemplate.title, Permission.MANAGE_TESTCASE_TEMPLATES),
        ("runbook", Runbook, Runbook.name, Permission.RUNBOOK_EDIT),
    )
    curated = False
    total, items = 0, []
    for lib, model, title_col, perm in libraries:
        if not await has_global_permission(user, perm, db):
            continue
        curated = True
        rows = (await db.execute(
            select(model.id, title_col.label("title"), model.updated_at, func.count().over().label("total"))
            .where(model.status == TemplateStatus.SUBMITTED,
                   or_(model.created_by.is_(None), model.created_by != user.id))
            .order_by(model.updated_at.asc(), model.id)
            .limit(MY_QUEUE_TOP)
        )).all()
        if rows:
            total += rows[0].total
        items += [{"id": r.id, "title": r.title, "library": lib, "at": r.updated_at,
                   "link": library_link(lib, r.id)} for r in rows]
    if not curated:
        return None
    items.sort(key=lambda i: (i["at"], i["id"]))
    return {"total": total, "items": items[:MY_QUEUE_TOP]}


async def my_queue(db: AsyncSession, user) -> dict:
    return {
        "reviews": await _reviews(db, user),
        "mentions": await _mentions(db, user),
        "ending_soon": await _ending_soon(db, user),
        "template_reviews": await _template_reviews(db, user),
    }
