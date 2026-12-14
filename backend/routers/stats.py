from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, extract, case, or_, distinct
from datetime import datetime, timedelta
from typing import Optional
from database import get_db
import schemas.stats as stats_schemas
from models.user import User
from models.finding import Finding, Severity
from models.engagement import Engagement
from models.evidence import Evidence
from models.testcase import TestCase
from models.cleanup_artifact import CleanupArtifact
from models.associations import EngagementAssignment
from models.discussion import ActivityLog
from auth.dependencies import get_current_user
from auth.rbac import apply_stats_scope, scope_to_assignments
from utils.timeutil import parse_iso_range_end, parse_iso_utc, utcnow
from utils import status_roles

router = APIRouter(prefix="/stats", tags=["stats"])


def _parse_date_range(start_date: str = None, end_date: str = None, days: int = None):
    """Helper to parse date range from query params."""
    if start_date and end_date:
        start = parse_iso_utc(start_date)
        end = parse_iso_range_end(end_date)
        return start, end
    elif days:
        end = utcnow()
        start = end - timedelta(days=days)
        return start, end
    return None, None


async def _client_engagements(client_id: Optional[str], db: AsyncSession, current_user):
    """The ``client_id`` filter: None when not given, else a subquery of the
    engagements of that client and its descendants. 404s (like the client
    pages) when the caller can't see the client, so the filter can't be used
    to read a hidden client's numbers. It narrows the stats scope; it never
    widens it."""
    if not client_id:
        return None
    from routers.clients import _ensure_client_visible, get_descendant_client_ids
    await _ensure_client_visible(client_id, current_user, db)
    ids = await get_descendant_client_ids(db, {client_id})
    return select(Engagement.id).where(Engagement.client_id.in_(ids)).scalar_subquery()


def _in_client(query, column, client_engs):
    """Narrow ``query`` to the client's engagements (see _client_engagements)."""
    return query if client_engs is None else query.where(column.in_(client_engs))


def _numeric_cvss():
    """Finding.cvss_score for findings scored on a numeric scale, else NULL
    (which AVG skips). A categorical model (USAF RAC...) stores a nominal
    sort key in cvss_score, not a CVSS score; averaging those in skewed
    every "avg CVSS"."""
    from scoring.registry import scoring_registry
    categorical = [m.id for m in scoring_registry.list() if m.score_kind == "categorical"]
    if not categorical:
        return Finding.cvss_score
    return case((Finding.score_model.is_(None) | Finding.score_model.notin_(categorical), Finding.cvss_score))


@router.get("/overview", response_model=stats_schemas.OverviewStats)
async def get_overview_stats(
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get high-level overview statistics."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)

    client_engs = await _client_engagements(client_id, db, current_user)

    # Base queries — evidence joins through Finding so engagement scoping
    # can be applied on Finding.engagement_id uniformly.
    findings_query = select(func.count(Finding.id))
    engagements_query = select(func.count(Engagement.id))
    active_engagements_query = select(func.count(Engagement.id)).where(
        Engagement.status.in_(list(status_roles.ENGAGEMENT_ACTIVE))
    )
    # Evidence on a test case or the engagement itself counts too (the inner
    # join through Finding counted finding evidence only); its engagement is
    # its own engagement_id, else its finding's / test case's.
    evidence_query = (
        select(func.count(Evidence.id))
        .outerjoin(Finding, Evidence.finding_id == Finding.id)
        .outerjoin(TestCase, Evidence.testcase_id == TestCase.id)
    )
    evidence_engagement = func.coalesce(Evidence.engagement_id, Finding.engagement_id, TestCase.engagement_id)
    critical_high_query = select(func.count(Finding.id)).where(
        Finding.severity.in_([Severity.CRITICAL, Severity.HIGH])
    )
    critical_query = select(func.count(Finding.id)).where(Finding.severity == Severity.CRITICAL)

    # Avg CVSS
    avg_cvss_query = select(func.avg(_numeric_cvss())).where(Finding.cvss_score.isnot(None))

    # Active users (users who created findings/engagements in last 30 days)
    thirty_days_ago = utcnow() - timedelta(days=30)
    user_activity_query = select(func.count(func.distinct(Finding.created_by))).where(
        Finding.created_at >= thirty_days_ago
    )

    # Total team members
    total_users_query = select(func.count(User.id)).where(User.is_active == True)

    # Apply engagement scoping
    findings_query = _in_client(scope_to_assignments(findings_query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)
    engagements_query = _in_client(scope_to_assignments(engagements_query, Engagement.id, engagement_id, is_admin, allowed), Engagement.id, client_engs)
    active_engagements_query = _in_client(scope_to_assignments(active_engagements_query, Engagement.id, engagement_id, is_admin, allowed), Engagement.id, client_engs)
    evidence_query = _in_client(scope_to_assignments(evidence_query, evidence_engagement, engagement_id, is_admin, allowed), evidence_engagement, client_engs)
    critical_high_query = _in_client(scope_to_assignments(critical_high_query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)
    critical_query = _in_client(scope_to_assignments(critical_query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)
    avg_cvss_query = _in_client(scope_to_assignments(avg_cvss_query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)
    user_activity_query = _in_client(scope_to_assignments(user_activity_query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)
    
    # Run queries sequentially (AsyncSession uses a single connection, not concurrency-safe)
    total_findings = (await db.execute(findings_query)).scalar()
    total_engagements = (await db.execute(engagements_query)).scalar()
    active_engagements = (await db.execute(active_engagements_query)).scalar()
    total_evidence = (await db.execute(evidence_query)).scalar()
    critical_high_findings = (await db.execute(critical_high_query)).scalar()
    critical_findings = (await db.execute(critical_query)).scalar()
    avg_cvss = (await db.execute(avg_cvss_query)).scalar()
    active_users = (await db.execute(user_activity_query)).scalar()
    total_users = (await db.execute(total_users_query)).scalar()
    
    return {
        "total_findings": total_findings,
        "total_engagements": total_engagements,
        "active_engagements": active_engagements,
        "total_evidence": total_evidence,
        "critical_high_findings": critical_high_findings,
        "critical_findings": critical_findings,
        "active_users": active_users,
        "total_users": total_users,
        "avg_cvss": round(avg_cvss, 1) if avg_cvss else 0,
    }


@router.get("/findings-timeline", response_model=stats_schemas.FindingsTimeline)
async def get_findings_timeline(
    days: int = None,
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get findings created over time (grouped by day)."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)

    client_engs = await _client_engagements(client_id, db, current_user)

    # Determine date range
    start, end = _parse_date_range(start_date, end_date, days or 30)

    # Group findings by date
    date_col = func.date_trunc('day', Finding.created_at).label('date')

    query = select(
        date_col,
        func.count(Finding.id).label('count')
    ).where(Finding.created_at >= start, Finding.created_at <= end)

    query = _in_client(scope_to_assignments(query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)

    result = await db.execute(
        query.group_by(date_col)
        .order_by(date_col)
    )
    
    timeline_data = [
        {
            "date": row.date.strftime("%Y-%m-%d"),
            "count": row.count
        }
        for row in result.all()
    ]
    
    return {"timeline": timeline_data, "start_date": start.isoformat(), "end_date": end.isoformat()}


@router.get("/severity-distribution", response_model=stats_schemas.SeverityDistribution)
async def get_severity_distribution(
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get distribution of findings by severity."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)

    client_engs = await _client_engagements(client_id, db, current_user)

    query = select(
        Finding.severity,
        func.count(Finding.id).label('count')
    ).group_by(Finding.severity)

    # A bare end date counts that whole day, as the other finding charts do
    # (it stopped at the day's first instant, leaving today out).
    start, end = _parse_date_range(start_date, end_date)
    if start and end:
        query = query.where(Finding.created_at >= start, Finding.created_at <= end)

    query = _in_client(scope_to_assignments(query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)

    result = await db.execute(query)
    
    distribution = [
        {
            "severity": row.severity.value,
            "count": row.count
        }
        for row in result.all()
    ]
    
    return {"distribution": distribution}


@router.get("/user-activity", response_model=stats_schemas.UserActivity)
async def get_user_activity(
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get top contributors by all activity log entries (excluding note auto-saves)."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)

    client_engs = await _client_engagements(client_id, db, current_user)

    query = select(
        User.username,
        User.full_name,
        User.profile_photo,
        User.role,
        func.count(ActivityLog.id).label('activity_count'),
    ).join(ActivityLog, ActivityLog.user_id == User.id).where(
        # Exclude note auto-save activity since it fires every few seconds
        ActivityLog.action != 'updated_note'
    )

    # A bare end date counts that whole day, as the other charts do.
    start, end = _parse_date_range(start_date, end_date)
    if start and end:
        query = query.where(ActivityLog.created_at >= start, ActivityLog.created_at <= end)

    query = _in_client(scope_to_assignments(query, ActivityLog.engagement_id, engagement_id, is_admin, allowed), ActivityLog.engagement_id, client_engs)

    query = query.group_by(
        User.id, User.username, User.full_name, User.profile_photo, User.role
    ).order_by(func.count(ActivityLog.id).desc()).limit(10)

    result = await db.execute(query)

    activity = [
        {
            # In global-mode stats for non-admins, drop the per-user
            # identifiers so the top-contributors list shows role and
            # activity count only — useful for org-wide pulse without
            # naming specific operators.
            "username": None if strip_identifiers else row.username,
            "full_name": None if strip_identifiers else row.full_name,
            "profile_photo": None if strip_identifiers else row.profile_photo,
            "role": row.role.value,
            "activity_count": row.activity_count,
        }
        for row in result.all()
    ]

    return {"top_contributors": activity}


@router.get("/engagement-status", response_model=stats_schemas.EngagementStatusDistribution)
async def get_engagement_status(
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get distribution of engagements by status."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)

    client_engs = await _client_engagements(client_id, db, current_user)

    query = select(
        Engagement.status,
        func.count(Engagement.id).label('count')
    ).group_by(Engagement.status)

    # Engagements created in the range; a bare end date counts that whole
    # day (it stopped at the day's first instant), so a bar matches the
    # engagements list's created_after / created_before.
    start, end = _parse_date_range(start_date, end_date)
    if start and end:
        query = query.where(Engagement.created_at >= start, Engagement.created_at <= end)

    query = _in_client(scope_to_assignments(query, Engagement.id, engagement_id, is_admin, allowed), Engagement.id, client_engs)

    result = await db.execute(query)
    
    distribution = [
        {
            "status": row.status.value,
            "count": row.count
        }
        for row in result.all()
    ]
    
    return {"distribution": distribution}


# ──────────────────────────────────────────────────────────────
# NEW STATS ENDPOINTS
# ──────────────────────────────────────────────────────────────

@router.get("/findings-by-category", response_model=stats_schemas.FindingsByCategory)
async def get_findings_by_category(
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get distribution of findings by category."""
    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)
    client_engs = await _client_engagements(client_id, db, current_user)

    query = select(
        func.coalesce(Finding.category, 'Uncategorized').label('category'),
        func.count(Finding.id).label('count')
    ).group_by(Finding.category)

    start, end = _parse_date_range(start_date, end_date)
    if start and end:
        query = query.where(Finding.created_at >= start, Finding.created_at <= end)
    query = _in_client(scope_to_assignments(query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)

    query = query.order_by(func.count(Finding.id).desc()).limit(15)
    result = await db.execute(query)

    return {"categories": [{"category": r.category, "count": r.count} for r in result.all()]}


@router.get("/findings-by-status", response_model=stats_schemas.FindingsByStatus)
async def get_findings_by_status(
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get distribution of findings by status."""
    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)
    client_engs = await _client_engagements(client_id, db, current_user)

    query = select(
        Finding.status,
        func.count(Finding.id).label('count')
    ).group_by(Finding.status)

    start, end = _parse_date_range(start_date, end_date)
    if start and end:
        query = query.where(Finding.created_at >= start, Finding.created_at <= end)
    query = _in_client(scope_to_assignments(query, Finding.engagement_id, engagement_id, is_admin, allowed), Finding.engagement_id, client_engs)

    result = await db.execute(query)

    return {"statuses": [{"status": r.status, "count": r.count} for r in result.all()]}


@router.get("/engagement-types", response_model=stats_schemas.EngagementTypes)
async def get_engagement_types(
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get distribution of engagements by type. ``engagement_id`` narrows it
    to that one engagement (the dashboard's engagement scope)."""
    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)

    query = select(
        Engagement.engagement_type,
        func.count(Engagement.id).label('count')
    ).group_by(Engagement.engagement_type)

    start, end = _parse_date_range(start_date, end_date)
    if start and end:
        query = query.where(Engagement.created_at >= start, Engagement.created_at <= end)
    query = scope_to_assignments(query, Engagement.id, engagement_id, is_admin, allowed)

    query = query.order_by(func.count(Engagement.id).desc())
    result = await db.execute(query)

    return {"types": [{"type": r.engagement_type, "count": r.count} for r in result.all()]}


@router.get("/engagement-metrics", response_model=stats_schemas.EngagementMetrics)
async def get_engagement_metrics(
    start_date: str = None,
    end_date: str = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get aggregate engagement metrics: avg duration, findings per engagement, avg CVSS per engagement, by client."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(None, db, current_user)
    start, end = _parse_date_range(start_date, end_date)

    # Avg duration of completed engagements (in days)
    dur_query = select(
        func.avg(
            extract('epoch', Engagement.end_date) - extract('epoch', Engagement.start_date)
        ).label('avg_seconds')
    ).where(
        Engagement.start_date.isnot(None),
        Engagement.end_date.isnot(None)
    )
    if start and end:
        dur_query = dur_query.where(Engagement.created_at >= start, Engagement.created_at <= end)
    dur_query = scope_to_assignments(dur_query, Engagement.id, None, is_admin, allowed)
    dur_result = await db.execute(dur_query)
    avg_seconds = dur_result.scalar()
    avg_duration_days = round(avg_seconds / 86400, 1) if avg_seconds else 0

    # Findings per engagement
    fpe_query = select(
        Engagement.id.label('engagement_id'),
        Engagement.name.label('engagement'),
        Engagement.client_name.label('client'),
        func.count(Finding.id).label('findings_count'),
        func.avg(_numeric_cvss()).label('avg_cvss')
    ).outerjoin(Finding, Finding.engagement_id == Engagement.id).group_by(
        Engagement.id, Engagement.name, Engagement.client_name
    ).order_by(func.count(Finding.id).desc()).limit(20)

    if start and end:
        fpe_query = fpe_query.where(Engagement.created_at >= start, Engagement.created_at <= end)
    fpe_query = scope_to_assignments(fpe_query, Engagement.id, None, is_admin, allowed)

    fpe_result = await db.execute(fpe_query)
    per_engagement = [
        {
            # Engagement + client names stripped in global mode for non-admins
            # so platform-wide leaderboards don't reveal who's the customer.
            "engagement_id": None if strip_identifiers else r.engagement_id,
            "engagement": None if strip_identifiers else r.engagement,
            "client": None if strip_identifiers else r.client,
            "findings_count": r.findings_count,
            "avg_cvss": round(r.avg_cvss, 1) if r.avg_cvss else 0
        }
        for r in fpe_result.all()
    ]

    # Engagements by client: one row per client record (as /client-stats
    # groups), so a row maps onto the engagements list's client filter;
    # engagements with no client record group by their free-text name.
    from models.client import Client
    client_key = case(
        (Engagement.client_id.isnot(None), func.concat("id:", Engagement.client_id)),
        else_=func.concat("name:", Engagement.client_name),
    )
    client_query = select(
        func.max(func.coalesce(Client.name, Engagement.client_name)).label('client'),
        func.max(Engagement.client_id).label('client_id'),
        func.count(Engagement.id).label('count')
    ).select_from(Engagement).outerjoin(Client, Client.id == Engagement.client_id) \
        .group_by(client_key).order_by(func.count(Engagement.id).desc(), client_key).limit(10)
    if start and end:
        client_query = client_query.where(Engagement.created_at >= start, Engagement.created_at <= end)
    client_query = scope_to_assignments(client_query, Engagement.id, None, is_admin, allowed)
    client_result = await db.execute(client_query)
    by_client = [
        {
            "client": None if strip_identifiers else r.client,
            "client_id": None if strip_identifiers else r.client_id,
            "count": r.count,
        }
        for r in client_result.all()
    ]

    return {
        "avg_duration_days": avg_duration_days,
        "per_engagement": per_engagement,
        "by_client": by_client,
    }


@router.get("/operator-performance", response_model=stats_schemas.OperatorPerformance)
async def get_operator_performance(
    start_date: str = None,
    end_date: str = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Per-operator breakdown: findings by severity, engagement count, test cases executed."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(None, db, current_user)
    start, end = _parse_date_range(start_date, end_date)

    # Per-user findings with severity breakdown
    severity_cases = {
        sev: func.count(case((Finding.severity == sev, Finding.id))).label(sev.value.lower())
        for sev in Severity
    }

    findings_query = select(
        User.id.label('user_id'),
        User.username,
        User.full_name,
        User.profile_photo,
        User.role,
        User.last_active,
        func.count(Finding.id).label('total_findings'),
        *severity_cases.values(),
    )
    # Range and scope go in the join condition: in the WHERE, an operator
    # whose findings were all outside the range (or outside the caller's
    # engagements) had every joined row filtered out and vanished from the
    # list instead of showing zero.
    join_on = Finding.created_by == User.id
    if start and end:
        join_on = join_on & (Finding.created_at >= start) & (Finding.created_at <= end)
    if not is_admin:
        join_on = join_on & Finding.engagement_id.in_(allowed)
    findings_query = findings_query.outerjoin(Finding, join_on).where(User.is_active == True)

    findings_query = findings_query.group_by(
        User.id, User.username, User.full_name, User.profile_photo, User.role, User.last_active
    )
    findings_result = await db.execute(findings_query)
    user_findings = {r.user_id: r for r in findings_result.all()}

    # Engagements per user
    eng_query = select(
        EngagementAssignment.user_id,
        func.count(EngagementAssignment.engagement_id).label('engagement_count')
    ).group_by(EngagementAssignment.user_id)
    eng_query = scope_to_assignments(eng_query, EngagementAssignment.engagement_id, None, is_admin, allowed)
    eng_result = await db.execute(eng_query)
    user_engs = {r.user_id: r.engagement_count for r in eng_result.all()}

    # Test cases executed per user
    tc_query = select(
        TestCase.created_by,
        func.count(TestCase.id).label('total'),
        func.count(case((TestCase.is_executed == True, TestCase.id))).label('executed'),
        func.count(case((TestCase.is_successful == True, TestCase.id))).label('successful'),
    ).group_by(TestCase.created_by)
    if start and end:
        tc_query = tc_query.where(TestCase.created_at >= start, TestCase.created_at <= end)
    tc_query = scope_to_assignments(tc_query, TestCase.engagement_id, None, is_admin, allowed)
    tc_result = await db.execute(tc_query)
    user_tc = {r.created_by: r for r in tc_result.all()}

    operators = []
    for uid, f in user_findings.items():
        tc = user_tc.get(uid)
        operators.append({
            # Per-operator identity stripped in global mode for non-admins —
            # role + counts give an aggregate view without naming people.
            "user_id": None if strip_identifiers else uid,
            "username": None if strip_identifiers else f.username,
            "full_name": None if strip_identifiers else f.full_name,
            "profile_photo": None if strip_identifiers else f.profile_photo,
            "role": f.role.value if f.role else "operator",
            "last_active": f.last_active.isoformat() if f.last_active else None,
            "total_findings": f.total_findings,
            "critical": f.critical,
            "high": f.high,
            "medium": f.medium,
            "low": f.low,
            "info": f.info,
            "engagement_count": user_engs.get(uid, 0),
            "testcases_total": tc.total if tc else 0,
            "testcases_executed": tc.executed if tc else 0,
            "testcases_successful": tc.successful if tc else 0,
        })

    # Sort by total findings desc
    operators.sort(key=lambda x: x['total_findings'], reverse=True)

    return {"operators": operators}


@router.get("/testcase-stats", response_model=stats_schemas.TestcaseStats)
async def get_testcase_stats(
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Test case execution, success and detection rates."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)

    client_engs = await _client_engagements(client_id, db, current_user)
    start, end = _parse_date_range(start_date, end_date)

    base = select(
        func.count(TestCase.id).label('total'),
        func.count(case((TestCase.is_executed == True, TestCase.id))).label('executed'),
        func.count(case((TestCase.is_successful == True, TestCase.id))).label('successful'),
    )
    if start and end:
        base = base.where(TestCase.created_at >= start, TestCase.created_at <= end)
    base = _in_client(scope_to_assignments(base, TestCase.engagement_id, engagement_id, is_admin, allowed), TestCase.engagement_id, client_engs)

    result = await db.execute(base)
    row = result.one()

    # By category
    cat_query = select(
        TestCase.category,
        func.count(TestCase.id).label('total'),
        func.count(case((TestCase.is_executed == True, TestCase.id))).label('executed'),
        func.count(case((TestCase.is_successful == True, TestCase.id))).label('successful'),
    ).group_by(TestCase.category).order_by(func.count(TestCase.id).desc())
    if start and end:
        cat_query = cat_query.where(TestCase.created_at >= start, TestCase.created_at <= end)
    cat_query = _in_client(scope_to_assignments(cat_query, TestCase.engagement_id, engagement_id, is_admin, allowed), TestCase.engagement_id, client_engs)
    cat_result = await db.execute(cat_query)

    # Detection results
    from utils.status_roles import detection_results
    results = await detection_results(db)
    det_query = select(TestCase.detection_result, func.count(TestCase.id)).group_by(TestCase.detection_result)
    if start and end:
        det_query = det_query.where(TestCase.created_at >= start, TestCase.created_at <= end)
    det_query = _in_client(scope_to_assignments(det_query, TestCase.engagement_id, engagement_id, is_admin, allowed), TestCase.engagement_id, client_engs)
    det_counts = dict((await db.execute(det_query)).all())
    by_outcome = {o: 0 for o in ("detected", "partial", "missed", "not_assessed")}
    for key, n in det_counts.items():
        by_outcome[results.outcome(key)] += n
    assessed = by_outcome["detected"] + by_outcome["partial"] + by_outcome["missed"]

    return {
        "by_detection": [{"result": k, "outcome": results.outcome(k), "count": det_counts.get(k, 0)}
                         for k in results.keys],
        "assessed": assessed,
        "detected": by_outcome["detected"],
        "partial": by_outcome["partial"],
        "missed": by_outcome["missed"],
        "detection_rate": round(by_outcome["detected"] / assessed * 100, 1) if assessed else 0,
        "total": row.total,
        "executed": row.executed,
        "successful": row.successful,
        "execution_rate": round(row.executed / row.total * 100, 1) if row.total else 0,
        "success_rate": round(row.successful / row.executed * 100, 1) if row.executed else 0,
        "by_category": [
            {
                "category": r.category,
                "total": r.total,
                "executed": r.executed,
                "successful": r.successful,
            }
            for r in cat_result.all()
        ],
    }


@router.get("/cleanup-stats", response_model=stats_schemas.CleanupStats)
async def get_cleanup_stats(
    start_date: str = None,
    end_date: str = None,
    engagement_id: str = None,
    client_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get cleanup artifact status distribution."""

    is_admin, allowed, strip_identifiers = await apply_stats_scope(engagement_id, db, current_user)

    client_engs = await _client_engagements(client_id, db, current_user)
    start, end = _parse_date_range(start_date, end_date)

    query = select(
        CleanupArtifact.status,
        func.count(CleanupArtifact.id).label('count')
    ).group_by(CleanupArtifact.status)

    if start and end:
        query = query.where(CleanupArtifact.created_at >= start, CleanupArtifact.created_at <= end)
    query = _in_client(scope_to_assignments(query, CleanupArtifact.engagement_id, engagement_id, is_admin, allowed), CleanupArtifact.engagement_id, client_engs)

    result = await db.execute(query)

    total_query = select(func.count(CleanupArtifact.id))
    if start and end:
        total_query = total_query.where(CleanupArtifact.created_at >= start, CleanupArtifact.created_at <= end)
    total_query = _in_client(scope_to_assignments(total_query, CleanupArtifact.engagement_id, engagement_id, is_admin, allowed), CleanupArtifact.engagement_id, client_engs)
    total_result = await db.execute(total_query)
    total = total_result.scalar()

    return {
        "total": total,
        "distribution": [{"status": r.status.value, "count": r.count} for r in result.all()],
    }


@router.get("/client-stats", response_model=stats_schemas.ClientStatsList)
async def get_client_stats(
    start_date: str = None,
    end_date: str = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Per-client statistics, one row per client record (Engagement.client_id,
    named from the client). Engagements with no client record group by their
    free-text client_name, as before clients existed."""
    from models.client import Client

    is_admin, allowed, strip_identifiers = await apply_stats_scope(None, db, current_user)
    start, end = _parse_date_range(start_date, end_date)

    # The group: the client record, else the free-text name (prefixed so a
    # name can't collide with an id).
    client_key = case(
        (Engagement.client_id.isnot(None), func.concat("id:", Engagement.client_id)),
        else_=func.concat("name:", Engagement.client_name),
    ).label("client_key")
    client_label = func.max(func.coalesce(Client.name, Engagement.client_name)).label("client")
    client_ref = func.max(Engagement.client_id).label("client_id")
    has_client = or_(Engagement.client_id.isnot(None), Engagement.client_name.isnot(None))

    def by_client(query):
        query = query.outerjoin(Client, Client.id == Engagement.client_id).where(has_client)
        if start and end:
            query = query.where(Engagement.created_at >= start, Engagement.created_at <= end)
        return scope_to_assignments(query, Engagement.id, None, is_admin, allowed)

    # ── Per-client engagement count, avg duration ──
    eng_query = by_client(select(
        client_key, client_label, client_ref,
        func.count(Engagement.id).label('engagement_count'),
        func.avg(
            extract('epoch', Engagement.end_date) - extract('epoch', Engagement.start_date)
        ).label('avg_seconds'),
    ).select_from(Engagement).where(
        Engagement.start_date.isnot(None),
        Engagement.end_date.isnot(None),
    ).group_by(client_key))
    client_eng = {r.client_key: r for r in (await db.execute(eng_query)).all()}

    # ── Per-client engagement types ──
    type_query = by_client(select(
        client_key, client_label, client_ref,
        Engagement.engagement_type,
        func.count(Engagement.id).label('cnt'),
    ).select_from(Engagement).group_by(client_key, Engagement.engagement_type))
    client_types: dict = {}
    names: dict = {}
    for r in (await db.execute(type_query)).all():
        client_types.setdefault(r.client_key, []).append({"type": r.engagement_type, "count": r.cnt})
        names[r.client_key] = (r.client, r.client_id)

    # ── Per-client findings with severity breakdown ──
    severity_cases = {
        sev: func.count(case((Finding.severity == sev, Finding.id))).label(sev.value.lower())
        for sev in Severity
    }
    findings_query = select(
        client_key, client_label, client_ref,
        func.count(Finding.id).label('total_findings'),
        func.avg(_numeric_cvss()).label('avg_cvss'),
        *severity_cases.values(),
    ).select_from(Engagement).join(Finding, Finding.engagement_id == Engagement.id) \
        .outerjoin(Client, Client.id == Engagement.client_id).where(has_client).group_by(client_key)
    if start and end:
        findings_query = findings_query.where(Finding.created_at >= start, Finding.created_at <= end)
    findings_query = scope_to_assignments(findings_query, Engagement.id, None, is_admin, allowed)
    client_findings = {r.client_key: r for r in (await db.execute(findings_query)).all()}

    # ── Merge ──
    for rows in (client_eng, client_findings):
        for k, r in rows.items():
            names.setdefault(k, (r.client, r.client_id))
    clients = []
    for key in sorted(set(client_eng) | set(client_findings)):
        e = client_eng.get(key)
        f = client_findings.get(key)
        name, cid = names.get(key, (None, None))
        avg_seconds = e.avg_seconds if e else None
        clients.append({
            # Client name and id stripped in global mode for non-admins. The
            # page remains usable as a platform-wide volume view (engagement
            # count, findings, avg CVSS) without naming customers.
            "client": None if strip_identifiers else name,
            "client_id": None if strip_identifiers else cid,
            "engagement_count": e.engagement_count if e else 0,
            "avg_duration_days": round(avg_seconds / 86400, 1) if avg_seconds else 0,
            "total_findings": f.total_findings if f else 0,
            "critical": f.critical if f else 0,
            "high": f.high if f else 0,
            "medium": f.medium if f else 0,
            "low": f.low if f else 0,
            "info": f.info if f else 0,
            "avg_cvss": round(f.avg_cvss, 1) if f and f.avg_cvss else 0,
            "engagement_types": client_types.get(key, []),
        })

    # Sort by total findings desc
    clients.sort(key=lambda x: x['total_findings'], reverse=True)

    return {"clients": clients}


@router.get("/time-on-task", response_model=stats_schemas.TimeOnTask)
async def time_on_task(
    engagement_id: Optional[str] = None,
    client_id: Optional[str] = None,
    days: int = 30,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Estimated effort per resource type ("time spent writing findings", etc.),
    derived from the append-only ActivityPing stream by bucketing each user's
    consecutive pings on a resource type into sessions (idle-timeout) and summing
    the in-session elapsed time plus a nominal tail per session.

    Aggregate + anonymised: totals per resource_type across contributors, with a
    distinct-contributor count — never per-named-user. Engagement-scoped via the
    standard stats scoping (admins / VIEW_ALL_ENGAGEMENTS see across engagements).
    """
    from models.activity_ping import ActivityPing

    is_admin, allowed, _strip = await apply_stats_scope(engagement_id, db, current_user)

    client_engs = await _client_engagements(client_id, db, current_user)
    days = max(1, min(days, 365))
    cutoff = datetime.utcnow() - timedelta(days=days)

    IDLE_SECONDS = 10 * 60          # gap > 10 min → new session
    TAIL_SECONDS = 60              # nominal work each session's final ping represents
    MIN_CONTRIBUTORS = 1          # raise for stricter anonymity (hide thin cohorts)

    # Sessionised in the database: each ping's gap to the same user's
    # previous ping on that resource type (lag over the window). A gap up to
    # IDLE_SECONDS is time worked; no previous ping or a longer gap starts a
    # session. Used to pull every ping of the window into Python.
    pings = select(
        ActivityPing.user_id.label("user_id"),
        ActivityPing.resource_type.label("resource_type"),
        func.extract("epoch", ActivityPing.created_at - func.lag(ActivityPing.created_at).over(
            partition_by=(ActivityPing.user_id, ActivityPing.resource_type),
            order_by=ActivityPing.created_at,
        )).label("gap"),
    ).where(ActivityPing.created_at >= cutoff)
    pings = _in_client(scope_to_assignments(pings, ActivityPing.engagement_id, engagement_id, is_admin, allowed), ActivityPing.engagement_id, client_engs).subquery()
    in_session = pings.c.gap <= IDLE_SECONDS
    rows = (await db.execute(
        select(
            pings.c.resource_type,
            func.coalesce(func.sum(pings.c.gap).filter(in_session), 0),
            func.count().filter(or_(pings.c.gap.is_(None), pings.c.gap > IDLE_SECONDS)),
            func.count(distinct(pings.c.user_id)),
            func.count(),
        ).group_by(pings.c.resource_type).order_by(pings.c.resource_type)
    )).all()
    per_type = {
        rtype: {"seconds": float(worked) + sessions * TAIL_SECONDS, "sessions": sessions,
                "users": contributors, "pings": n}
        for rtype, worked, sessions, contributors, n in rows
    }

    by_type = []
    for rtype, agg in sorted(per_type.items()):
        contributors = agg["users"]
        if contributors < MIN_CONTRIBUTORS:
            continue
        by_type.append({
            "resource_type": rtype,
            "total_minutes": round(agg["seconds"] / 60.0, 1),
            "sessions": agg["sessions"],
            "contributors": contributors,
            "pings": agg["pings"],
        })

    return {
        "days": days,
        "by_resource_type": by_type,
        "total_minutes": round(sum(r["total_minutes"] for r in by_type), 1),
    }
