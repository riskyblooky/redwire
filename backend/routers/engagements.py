from fastapi import APIRouter, Depends, HTTPException, Response, status, Query
from utils.listing import contains_pattern, like_escape
from utils import listing
from schemas.page import Page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import case, select, func, and_
from typing import List, Optional
import logging
from database import get_db
from models.user import User
from models.engagement import Engagement, EngagementStatus
from models.engagement_phase import EngagementPhase
from models.client import Client
from schemas.engagement import (
    EngagementCreate, EngagementUpdate, EngagementResponse,
    EngagementPhaseResponse, EngagementPhaseUpdate,
)
from auth.dependencies import get_current_user
from auth.rbac import has_engagement_perm, require_engagement_perm, scope_filter, sees_every_engagement, viewable_types, writes_every_engagement, permission_denied

from sqlalchemy.orm import selectinload
from models.associations import EngagementAssignment
from models.evidence import Evidence
from models.asset import Asset
from models.testcase import TestCase
from models.finding import Finding, Severity
from models.note import Note
from models.vault import VaultItem
from models.cleanup_artifact import CleanupArtifact
from models.associations import FindingAttackTechnique, TestCaseAttackTechnique
from models.associations import NoteFinding, NoteTestCase, NoteAsset, NoteVaultItem, NoteCleanupArtifact
from models.associations import IntelItemFinding, IntelItemTestCase, InfraItemFinding, InfraItemTestCase
from models.intel_item import IntelItem
from models.infra_item import InfraItem
from models.discussion import Thread
from schemas.evidence import EvidenceResponse
from schemas.rbac import EngagementRoleResponse
from fastapi import UploadFile, File, Form
from utils.collaboration import create_activity_log, build_change_summary, compute_changes_dict
from utils.custom_fields import validate_custom_fields
from utils.scoring_policy import assert_engagement_policy_allowed
from auth.permissions import has_global_permission
from models.permission import Permission
from datetime import date, datetime, timedelta
from utils.timeutil import wall_clock
from utils.deep_links import resource_link
from utils import status_roles

logger = logging.getLogger(__name__)

from schemas.engagement import AssetLinks, EngagementCounts, IntelInfraLinks, NoteLinks

router = APIRouter(prefix="/engagements", tags=["engagements"])


# ── Helper: auto-create default phases ──────────────────────────
# Engagement / phase dates are wall-clock (see utils/timeutil).
_naive = wall_clock


def default_phase_ranges(start, end) -> dict:
    """The automatic phase layout: {sort_order: (planned_start, planned_end)}.

    The default phases split the engagement's date range evenly (at least a
    day each; the last one ends on the engagement's end date). Without both
    dates every phase is undated."""
    start, end = _naive(start), _naive(end)
    if not start or not end:
        return {order: (None, None) for _, order in EngagementPhase.DEFAULT_PHASES}
    total_days = max((end - start).days, 4)  # at least 1 day per phase
    phase_count = len(EngagementPhase.DEFAULT_PHASES)
    days_per_phase = total_days / phase_count
    layout = {}
    for _, order in EngagementPhase.DEFAULT_PHASES:
        p_start = start + timedelta(days=int(order * days_per_phase))
        p_end = end if order == phase_count - 1 else start + timedelta(days=int((order + 1) * days_per_phase))
        layout[order] = (p_start, p_end)
    return layout


async def auto_create_default_phases(db: AsyncSession, engagement: Engagement):
    """Create the default phases, evenly distributed across the engagement's
    date range (undated when it has no range)."""
    layout = default_phase_ranges(engagement.start_date, engagement.end_date)
    for phase_name, order in EngagementPhase.DEFAULT_PHASES:
        p_start, p_end = layout[order]
        db.add(EngagementPhase(
            engagement_id=engagement.id,
            phase_name=phase_name,
            sort_order=order,
            planned_start=p_start,
            planned_end=p_end,
        ))


async def realign_auto_phases(db: AsyncSession, engagement_id: str, old_start, old_end, new_start, new_end) -> bool:
    """Re-spread the phases over a changed engagement date range — but only
    while they're still the automatic layout (undated, or exactly the split
    of the old range). Phases someone has adjusted are left alone. Returns
    whether they were moved."""
    if (_naive(old_start), _naive(old_end)) == (_naive(new_start), _naive(new_end)):
        return False
    phases = (await db.execute(
        select(EngagementPhase).where(EngagementPhase.engagement_id == engagement_id)
    )).scalars().all()
    defaults = dict(EngagementPhase.DEFAULT_PHASES)
    if not phases or len(phases) != len(defaults):
        return False
    old_layout = default_phase_ranges(old_start, old_end)
    for ph in phases:
        if defaults.get(ph.phase_name) != ph.sort_order:
            return False
        current = (_naive(ph.planned_start), _naive(ph.planned_end))
        if current != (None, None) and current != old_layout[ph.sort_order]:
            return False
    new_layout = default_phase_ranges(new_start, new_end)
    for ph in phases:
        ph.planned_start, ph.planned_end = new_layout[ph.sort_order]
    return True


def _inject_response(response: Response) -> Response:
    """Trivial dependency so ``response: Response`` can be injected into GET
    endpoints. FastAPI needs a marker (Depends/Query/Body) on the parameter
    to know it isn't a body — declaring `response: Response` directly on a
    GET (no body param present) makes it try to parse it as the request
    body and 422 on every call. See auth.py's login/verify_2fa for the
    pattern that works when a body IS present."""
    return response


# Whitelist of columns the client is allowed to sort on. Keys are exactly
# what the frontend's ``sortField`` state stores. Prevents ORDER BY
# injection and keeps the API contract explicit — anything not in this
# map is refused with a 400.
_SORTABLE = {
    "name": Engagement.name,
    "engagement_type": Engagement.engagement_type,
    "status": Engagement.status,
    "start_date": Engagement.start_date,
    "end_date": Engagement.end_date,
    "created_at": Engagement.created_at,
}



async def _log_team_changes(db: AsyncSession, engagement, actor_id: str, *, added: set, removed: set) -> None:
    """One audit entry per member added to / removed from the team. These
    are also the ``assigned_user`` / ``removed_user`` automation triggers,
    which were offered in the rule editor but never fired: team changes
    were only logged as a generic ``updated_engagement``."""
    if not added and not removed:
        return
    rows = (await db.execute(
        select(User.id, User.username).where(User.id.in_(added | removed))
    )).all()
    names = {uid: uname for uid, uname in rows}
    for action, verb, ids in (("assigned_user", "Assigned", added), ("removed_user", "Removed", removed)):
        for uid in sorted(ids):
            await create_activity_log(
                db,
                engagement_id=engagement.id,
                user_id=actor_id,
                action=action,
                resource_type="engagement",
                resource_id=engagement.id,
                resource_name=engagement.name,
                details=f"{verb} {names.get(uid, 'a user')} {'to' if verb == 'Assigned' else 'from'} the team",
                extra_context={"target_user_id": uid, "target_username": names.get(uid)},
            )


async def _validate_assignments(db: AsyncSession, assignments_data, user_ids) -> None:
    """400 on an unknown user, unknown role or a user listed twice, rather
    than letting the FK / primary key fail as a 500 on commit.

    Any existing engagement role may be assigned, including to yourself:
    ENGAGEMENT_MANAGE_MEMBERS deliberately confers the right to hand out
    any role, and the assignment is always scoped to this one engagement
    (engagement_id comes from the path, never the body)."""
    from models.engagement_role import EngagementRole
    if assignments_data:
        uids = [a["user_id"] for a in assignments_data]
        role_ids = {a["role_id"] for a in assignments_data if a.get("role_id")}
    else:
        uids = list(user_ids or [])
        role_ids = set()
    if not uids:
        return
    if len(set(uids)) != len(uids):
        raise HTTPException(status_code=400, detail="A user is listed more than once in the team.")
    found = set((await db.execute(select(User.id).where(User.id.in_(uids)))).scalars().all())
    if missing := set(uids) - found:
        raise HTTPException(status_code=400, detail=f"Unknown user id(s): {', '.join(sorted(missing))}")
    if role_ids:
        found = set((await db.execute(select(EngagementRole.id).where(EngagementRole.id.in_(role_ids)))).scalars().all())
        if missing := role_ids - found:
            raise HTTPException(status_code=400, detail=f"Unknown engagement role id(s): {', '.join(sorted(missing))}")

@router.get("", response_model=Page[EngagementResponse])
async def get_engagements(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: listing.ListParams = Depends(listing.list_params(default_limit=25)),
    include_proposed: bool = Query(False, description="Include PROPOSED engagements in results"),
    mine: bool = Query(False, description="Restrict to the caller's assigned engagements even if they can otherwise see all"),
    engagement_status: Optional[List[EngagementStatus]] = Query(None, alias="status",
                                                               description="EngagementStatus values; any of them"),
    engagement_type: Optional[List[str]] = Query(None, alias="type",
                                                  description="engagement_type values (exact); any of them"),
    client_id: Optional[List[str]] = Query(None, description="Client ids; any of them (see include_descendants)."),
    include_descendants: bool = Query(True, description="With client_id: also the sub-clients' engagements."),
    created_after: Optional[date] = Query(None, description="Created on or after this day (UTC)."),
    created_before: Optional[date] = Query(None, description="Created on or before this day (UTC)."),
    start_date_from: Optional[str] = Query(None, description="Lower bound (inclusive) on start_date, ISO date"),
    start_date_to: Optional[str] = Query(None, description="Upper bound (inclusive) on start_date, ISO date"),
    tag_ids: Optional[str] = Query(None, description="CSV of tag ids — match engagements carrying any of them"),
    permission: Optional[Permission] = Query(None, description="Only engagements where the caller holds this engagement permission (e.g. finding_create, for a create form's picker)"),
    response: Response = Depends(_inject_response),
):
    """Get engagements. Admins/Team Leads see all, others see assigned ones.
    PROPOSED engagements are excluded by default (they live on the Planning page).

    Paginated via ``skip`` and ``limit``; the body is ``{items, total}``,
    ``total`` counting every match (also in ``X-Total-Count``).

    Server-side search/filter/sort so the returned page reflects the whole
    dataset, not just the current window:
      * ``q`` — case-insensitive substring on name / description / client_name.
        When present, results are ordered by a relevance bucket first
        (exact > starts-with > contains) with ``sort_by`` as the tiebreaker.
        This matches the client-side ``relevanceComparator`` semantics.
      * ``status`` / ``type`` — exact match filters; each may repeat (any of them).
      * ``client_id`` — repeatable; with ``include_descendants`` (default)
        the sub-clients' engagements too. A client the caller can't see is
        a 404. It only narrows: the assignment scoping still applies.
      * ``created_after`` / ``created_before`` — whole UTC days, both
        inclusive, on ``created_at`` (the Stats engagement charts' window).
      * ``start_date_from`` / ``start_date_to`` — inclusive ISO date bounds
        on ``start_date``.
      * ``sort_by`` / ``sort_order`` — whitelisted columns only.
    """
    # Proposed-engagement visibility gates on the assignable VIEW_ALL_ENGAGEMENTS
    # (ADMIN/READ_ONLY_ADMIN bypass as a read; otherwise a group grant).
    if include_proposed and not await has_global_permission(current_user, Permission.VIEW_ALL_ENGAGEMENTS, db):
        raise permission_denied(Permission.VIEW_ALL_ENGAGEMENTS, "include proposed engagements")

    # The shared list parameters (skip / limit / q / sort_by / sort_order);
    # an unsent sort_order is newest-first for every column here.
    skip, limit, q = page.skip, page.limit, page.q
    sort_by = page.sort_by or "start_date"
    sort_order = "asc" if page.descending is False else "desc"
    if sort_by not in _SORTABLE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid sort_by: {sort_by}. Allowed: {sorted(_SORTABLE)}",
        )

    # Build the shared filter WHERE first so the count and the paged list
    # apply exactly the same predicate. Eager-loads and ordering are only
    # attached to the paged query — the count doesn't need them.
    base_filters = []
    if not include_proposed:
        base_filters.append(Engagement.status != status_roles.ENGAGEMENT_PIPELINE)

    # "See all engagements" is granted by the admin roles OR the
    # VIEW_ALL_ENGAGEMENTS global permission (via a group). The list endpoint
    # previously only checked the role trio, so a user granted the permission
    # could open a single engagement by URL (check_engagement_permission
    # honors it) but saw an empty list here — the regression this fixes.
    # `mine=true` lets an all-access user (admin / VIEW_ALL) narrow the list to
    # just their own assignments — so it forces the assignment filter on.
    can_view_all = (not mine) and (
        sees_every_engagement(current_user)
        or await has_global_permission(current_user, Permission.VIEW_ALL_ENGAGEMENTS, db)
    )
    if not can_view_all:
        # Assignment only. A client-access grant shows the client (and its
        # engagement summaries) but doesn't open the engagements themselves,
        # so listing them here produced rows whose GET answered 403.
        base_filters.append(Engagement.assigned_users.any(User.id == current_user.id))

    if permission is not None and (clause := scope_filter(current_user, Engagement.id, permission)) is not None:
        base_filters.append(clause)

    # Text search — mirror client-side behavior (name / description / client_name,
    # case-insensitive substring, all three OR'd).
    if q:
        base_filters.append(listing.search_clause(q, [Engagement.name, Engagement.description, Engagement.client_name]))

    if engagement_status:
        # Typed as the enum, so an unknown value is a 422 like every other
        # list's status filter.
        base_filters.append(Engagement.status.in_(list(dict.fromkeys(engagement_status))))

    from utils.list_scope import as_list, check_count, client_engagements
    engagement_types, client_ids = as_list(engagement_type), as_list(client_id)
    check_count("type", engagement_types)
    check_count("client_id", client_ids)
    if any(len(t) > 100 for t in engagement_types):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="An engagement type is at most 100 characters")
    if engagement_types:
        base_filters.append(Engagement.engagement_type.in_(engagement_types))

    # Narrows only: the assignment filter above still applies.
    client_engs = await client_engagements(current_user, client_ids, include_descendants, db)
    if client_engs is not None:
        base_filters.append(Engagement.id.in_(client_engs))

    if created_after:
        base_filters.append(Engagement.created_at >= datetime.combine(created_after, datetime.min.time()))
    if created_before:
        # Inclusive: through the end of that day (UTC), as the stats ranges.
        base_filters.append(Engagement.created_at < datetime.combine(created_before + timedelta(days=1), datetime.min.time()))

    from utils.timeutil import parse_iso_range_end, parse_iso_utc
    if start_date_from:
        try:
            dt_from = parse_iso_utc(start_date_from)
        except ValueError:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Invalid start_date_from: {start_date_from}")
        base_filters.append(Engagement.start_date >= dt_from)
    if start_date_to:
        try:
            dt_to = parse_iso_range_end(start_date_to)
        except ValueError:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Invalid start_date_to: {start_date_to}")
        base_filters.append(Engagement.start_date <= dt_to)

    if tag_ids:
        from models.finding import Tag
        _tag_id_list = [t.strip() for t in tag_ids.split(",") if t.strip()]
        if _tag_id_list:
            base_filters.append(Engagement.tags.any(Tag.id.in_(_tag_id_list)))

    count_stmt = select(func.count()).select_from(Engagement)
    for f in base_filters:
        count_stmt = count_stmt.where(f)
    total = (await db.execute(count_stmt)).scalar_one()
    response.headers["X-Total-Count"] = str(total)

    query = select(Engagement).options(
        selectinload(Engagement.assigned_users),
        selectinload(Engagement.assignment_details).selectinload(EngagementAssignment.role),
        selectinload(Engagement.client).selectinload(Client.client_type),
        selectinload(Engagement.phases),
        selectinload(Engagement.tags),
    )
    for f in base_filters:
        query = query.where(f)

    sort_col = _SORTABLE[sort_by]
    # Rows without a value (legacy/imported engagements with no dates) sort
    # last either way; Postgres puts NULLs first under DESC, so the default
    # start_date-desc list opened on undated rows.
    primary = (sort_col.asc() if sort_order == "asc" else sort_col.desc()).nulls_last()

    if q:
        # Mirror getSearchRelevance from the frontend: 0=exact, 1=starts-with,
        # 2=contains, 3=none. Use LEAST() across the same three fields the
        # search filter above OR'd on, so the best-matching field per row
        # dictates the bucket. Rows failing the search WHERE never enter
        # here (relevance would be 3), so LEAST across 0/1/2 is well-defined.
        exact = q.lower()
        starts = like_escape(q.lower()) + "%"
        contains = contains_pattern(q.lower())

        def _rel(col):
            return case(
                (func.lower(col) == exact, 0),
                (func.lower(col).like(starts, escape="\\"), 1),
                (func.lower(col).like(contains, escape="\\"), 2),
                else_=3,
            )
        relevance = func.least(
            _rel(Engagement.name),
            _rel(Engagement.client_name),
            _rel(Engagement.description),
        )
        query = query.order_by(relevance.asc(), primary)
    else:
        query = query.order_by(primary)
    # id breaks ties (many rows share a start_date), so paging with skip/limit
    # neither repeats nor drops rows between pages.
    query = query.order_by(Engagement.id)

    query = query.offset(skip).limit(limit)

    result = await db.execute(query)
    engagements = result.scalars().all()
    return listing.page(engagements, total)


@router.get("/proposed", response_model=List[EngagementResponse])
async def get_proposed_engagements(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get only PROPOSED engagements. Used by the Planning page."""
    # Gates on the assignable VIEW_ALL_ENGAGEMENTS (same as ?include_proposed above).
    if not await has_global_permission(current_user, Permission.VIEW_ALL_ENGAGEMENTS, db):
        raise permission_denied(Permission.VIEW_ALL_ENGAGEMENTS, "view proposed engagements")

    query = (
        select(Engagement)
        .options(
            selectinload(Engagement.assigned_users),
            selectinload(Engagement.assignment_details).selectinload(EngagementAssignment.role),
            selectinload(Engagement.client).selectinload(Client.client_type),
            selectinload(Engagement.phases),
            selectinload(Engagement.tags),
        )
        .where(Engagement.status == status_roles.ENGAGEMENT_PIPELINE)
        .order_by(Engagement.start_date.asc())
    )
    result = await db.execute(query)
    return result.scalars().all()

@router.get("/{engagement_id}", response_model=EngagementResponse)
async def get_engagement(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a specific engagement by ID. Admins/Team Leads see all, others see assigned ones."""
    result = await db.execute(
        select(Engagement)
        .options(
            selectinload(Engagement.assigned_users),
            selectinload(Engagement.assignment_details).selectinload(EngagementAssignment.role),
            selectinload(Engagement.client).selectinload(Client.client_type),
            selectinload(Engagement.phases),
            selectinload(Engagement.tags),
        )
        .where(Engagement.id == engagement_id)
    )
    engagement = result.scalar_one_or_none()
    
    if not engagement:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Engagement not found"
        )

    # Authorization Check using RBAC
    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_VIEW, db, action="view this engagement")
    
    return engagement


@router.get("/{engagement_id}/counts", response_model=EngagementCounts, response_model_exclude_none=True)
async def get_engagement_counts(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Lightweight per-resource counts for the engagement detail tab badges.

    Returns a plain ``COUNT(*)`` per resource so the detail page can render its
    tab badges without eagerly loading every asset / finding / test case up
    front. The actual lists are fetched lazily by each tab when it is opened.
    """
    # Existence + access check (mirrors get_engagement).
    exists = await db.execute(select(Engagement.id).where(Engagement.id == engagement_id))
    if exists.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")

    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_VIEW, db, action="view this engagement")

    async def _count(model, *extra) -> int:
        stmt = select(func.count()).select_from(model).where(model.engagement_id == engagement_id, *extra)
        return int((await db.execute(stmt)).scalar_one() or 0)

    # Distinct ATT&CK techniques mapped to this engagement's findings or test
    # cases — drives the always-visible ATT&CK tab badge. Cheap association-table
    # count; the full coverage breakdown loads lazily when the tab is opened.
    techniques_union = (
        select(FindingAttackTechnique.technique_id)
        .join(Finding, Finding.id == FindingAttackTechnique.finding_id)
        .where(Finding.engagement_id == engagement_id)
        .union(
            select(TestCaseAttackTechnique.technique_id)
            .join(TestCase, TestCase.id == TestCaseAttackTechnique.testcase_id)
            .where(TestCase.engagement_id == engagement_id)
        )
    )
    attack_techniques = int(
        (await db.execute(select(func.count()).select_from(techniques_union.subquery()))).scalar_one() or 0
    )

    # Only what the caller may view: a count of vault items or findings is
    # still information about them, and the tabs it badges are hidden.
    from auth.rbac import engagement_permissions
    held = await engagement_permissions(current_user, engagement_id, db)
    counts = {}
    if Permission.ASSET_VIEW.value in held:
        counts["assets"] = await _count(Asset)
    if Permission.TESTCASE_VIEW.value in held:
        counts["testcases"] = await _count(TestCase)
        counts["testcases_executed"] = await _count(TestCase, TestCase.is_executed.is_(True))
    if Permission.FINDING_VIEW.value in held:
        counts["findings"] = await _count(Finding)
        counts["findings_critical"] = await _count(Finding, Finding.severity == Severity.CRITICAL)
        # The same gate as the ATT&CK coverage it badges.
        counts["attack_techniques"] = attack_techniques
    if Permission.NOTE_VIEW.value in held:
        counts["notes"] = await _count(Note)
    if Permission.VAULT_VIEW.value in held:
        counts["vault"] = await _count(VaultItem)
    if Permission.EVIDENCE_VIEW.value in held:
        counts["evidence"] = await _count(Evidence)
    if Permission.CLEANUP_VIEW.value in held:
        counts["cleanup"] = await _count(CleanupArtifact)
        counts["cleanup_pending"] = await _count(CleanupArtifact, CleanupArtifact.status.in_(list(status_roles.CLEANUP_OUTSTANDING)))
    return counts


@router.get("/{engagement_id}/note-links", response_model=NoteLinks)
async def get_engagement_note_links(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reverse map of note links per resource, for the "linked notes" tooltips
    on the findings / test-case / asset / vault / cleanup tables.

    Returns only ``{id, title}`` per linked note, keyed by resource id, so the
    tables can render their tooltips without downloading every note body.
    """
    # Existence + access check (mirrors get_engagement / counts).
    exists = await db.execute(select(Engagement.id).where(Engagement.id == engagement_id))
    if exists.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")

    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_VIEW, db, action="view this engagement")

    # Note titles follow the notes list's note_view rule. Without it the
    # maps are empty rather than a 403, so the tables still load.
    if not await has_engagement_perm(current_user, engagement_id, Permission.NOTE_VIEW, db):
        return {"finding": {}, "testcase": {}, "asset": {}, "vault_item": {}, "cleanup_artifact": {}}

    async def _links(resource_col, assoc_model) -> dict:
        rows = await db.execute(
            select(resource_col, Note.id, Note.title)
            .join(Note, Note.id == assoc_model.note_id)
            .where(Note.engagement_id == engagement_id)
        )
        out: dict[str, list[dict]] = {}
        for resource_id, note_id, title in rows.all():
            out.setdefault(resource_id, []).append({"id": note_id, "title": title})
        return out

    # Keyed by the linked record's id, so each map also needs that type's view.
    seen = await viewable_types(current_user, engagement_id, db)
    sources = {
        "finding": (NoteFinding.finding_id, NoteFinding),
        "testcase": (NoteTestCase.testcase_id, NoteTestCase),
        "asset": (NoteAsset.asset_id, NoteAsset),
        "vault_item": (NoteVaultItem.vault_item_id, NoteVaultItem),
        "cleanup_artifact": (NoteCleanupArtifact.cleanup_artifact_id, NoteCleanupArtifact),
    }
    # Keyed by record type, so each map is gated by its own key.
    return {k: (await _links(*src) if k in seen else {}) for k, src in sources.items()}


@router.get("/{engagement_id}/asset-links", response_model=AssetLinks)
async def get_engagement_asset_links(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The findings and test cases linked to each asset, for the assets
    table's link tooltips: ``{id, title}`` per link, keyed by asset id, so
    the table needn't download every finding and test case.

    Each half follows its list's rule (finding_view / testcase_view);
    without it that half is empty rather than a 403, so the table loads."""
    from models.associations import FindingAsset, TestCaseAsset
    from models.finding import Finding
    from models.testcase import TestCase

    exists = await db.execute(select(Engagement.id).where(Engagement.id == engagement_id))
    if exists.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")
    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_VIEW, db, action="view this engagement")

    async def _links(model, assoc, assoc_fk, permission) -> dict:
        if not await has_engagement_perm(current_user, engagement_id, permission, db):
            return {}
        rows = await db.execute(
            select(assoc.asset_id, model.id, model.title)
            .join(model, model.id == assoc_fk)
            .where(model.engagement_id == engagement_id)
            .order_by(func.lower(model.title))
        )
        out: dict[str, list[dict]] = {}
        for asset_id, item_id, title in rows.all():
            out.setdefault(asset_id, []).append({"id": item_id, "title": title})
        return out

    return {
        "finding": await _links(Finding, FindingAsset, FindingAsset.finding_id, Permission.FINDING_VIEW),
        "testcase": await _links(TestCase, TestCaseAsset, TestCaseAsset.testcase_id, Permission.TESTCASE_VIEW),
    }


@router.get("/{engagement_id}/intel-infra-links", response_model=IntelInfraLinks)
async def get_engagement_intel_infra_links(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Linked intel + infrastructure items per finding / test case, in one call.

    Replaces the per-row ``/intel/by-entity`` and ``/infra/by-entity`` fetches
    the findings/test-case tables were making (one pair per row). Returns just
    ``{id, title}`` (intel) / ``{id, name}`` (infra) keyed by resource id.
    """
    # Existence + access check (mirrors get_engagement / counts).
    exists = await db.execute(select(Engagement.id).where(Engagement.id == engagement_id))
    if exists.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")

    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_VIEW, db, action="view this engagement")

    # Intel / infra items are global records (intel_view / infra_view), keyed
    # here by finding / test case id (finding_view / testcase_view).
    seen = await viewable_types(current_user, engagement_id, db)
    if await has_global_permission(current_user, Permission.INTEL_VIEW, db):
        seen.add("intel")
    if await has_global_permission(current_user, Permission.INFRA_VIEW, db):
        seen.add("infra")

    async def _map(resource_fk_col, item_link_col, item_model, label_col, label_key, resource_model) -> dict:
        kind = "intel" if item_model is IntelItem else "infra"
        if kind not in seen or ("finding" if resource_model is Finding else "testcase") not in seen:
            return {}
        rows = await db.execute(
            select(resource_fk_col, item_model.id, label_col)
            .join(item_model, item_model.id == item_link_col)
            .join(resource_model, resource_model.id == resource_fk_col)
            .where(resource_model.engagement_id == engagement_id)
        )
        out: dict[str, list[dict]] = {}
        for resource_id, item_id, label in rows.all():
            out.setdefault(resource_id, []).append({"id": item_id, label_key: label})
        return out

    return {
        "intel": {
            "finding": await _map(IntelItemFinding.finding_id, IntelItemFinding.intel_item_id, IntelItem, IntelItem.title, "title", Finding),
            "testcase": await _map(IntelItemTestCase.testcase_id, IntelItemTestCase.intel_item_id, IntelItem, IntelItem.title, "title", TestCase),
        },
        "infra": {
            "finding": await _map(InfraItemFinding.finding_id, InfraItemFinding.infra_item_id, InfraItem, InfraItem.name, "name", Finding),
            "testcase": await _map(InfraItemTestCase.testcase_id, InfraItemTestCase.infra_item_id, InfraItem, InfraItem.name, "name", TestCase),
        },
    }


@router.post("", response_model=EngagementResponse, status_code=status.HTTP_201_CREATED)
async def create_engagement(
    engagement_data: EngagementCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new engagement."""
    # Assignable global CREATE_ENGAGEMENT (ADMIN bypasses inside
    # has_global_permission; the Team Leads group grants it). Was a hardcoded
    # role gate that made the group-grantable permission dead here.
    from auth.permissions import has_global_permission
    if not await has_global_permission(current_user, Permission.CREATE_ENGAGEMENT, db):
        raise permission_denied(Permission.CREATE_ENGAGEMENT, "create engagements")

    data = engagement_data.model_dump()
    await assert_engagement_policy_allowed(db, data.get("allowed_score_models"), data.get("default_score_model"))
    user_ids = data.pop("assigned_user_ids", [])
    assignments_data = data.pop("assignments", [])
    tag_ids = data.pop("tag_ids", []) or []
    
    # Strip empty client_id to prevent UUID DataError
    if not data.get("client_id"):
        data["client_id"] = None

    # Validate the client link. Previously we auto-populated client_name from
    # a matching Client row but silently kept the given client_id when it
    # didn't match anything, which created dangling FKs (the column is
    # nullable so no DB constraint fires). Now: if client_id is provided,
    # the client MUST exist. `client_name` still comes from the row so the
    # denormalised copy stays in sync with the client record.
    if data.get("client_id"):
        from models.client import Client
        client_result = await db.execute(select(Client).where(Client.id == data["client_id"]))
        client = client_result.scalar_one_or_none()
        if client is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Client not found: {data['client_id']}",
            )
        data["client_name"] = client.name
    
    # Engagement names must be globally unique (case-insensitive). Many
    # engagement-selector dropdowns key on name, so a duplicate makes picking
    # one select the wrong row — or both.
    _name = (data.get("name") or "").strip()
    data["name"] = _name  # stored trimmed: the unique index is on lower(btrim(name))
    if (await db.execute(
        select(Engagement.id).where(func.lower(Engagement.name) == _name.lower()).limit(1)
    )).scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="An engagement with this name already exists.")

    # Strip timezone info from dates (asyncpg requires naive datetimes for DateTime columns)
    for date_field in ('start_date', 'end_date'):
        if data.get(date_field) and hasattr(data[date_field], 'tzinfo') and data[date_field].tzinfo:
            data[date_field] = wall_clock(data[date_field])

    new_engagement = Engagement(
        **data,
        created_by=current_user.id
    )
    new_engagement.custom_fields = await validate_custom_fields("engagement", engagement_data.custom_fields, db)
    db.add(new_engagement)
    await db.flush() # Get ID

    # Handle assignments
    await _validate_assignments(db, assignments_data, user_ids)
    if assignments_data:
        for assign in assignments_data:
            new_assign = EngagementAssignment(
                engagement_id=new_engagement.id,
                user_id=assign["user_id"],
                role_id=assign["role_id"]
            )
            db.add(new_assign)
    elif user_ids:
        # Backward compatibility: assign with no specific role (or default if we had one)
        for uid in user_ids:
            new_assign = EngagementAssignment(
                engagement_id=new_engagement.id,
                user_id=uid
            )
            db.add(new_assign)
    
    db.add(new_engagement)
    await db.flush()  # Ensure engagement has an ID

    # Assign tags — foreign / unknown ids drop via the .in_() lookup.
    # Insert directly into the join table rather than going through the
    # ORM relationship: assigning to ``new_engagement.tags`` computes a
    # diff against the current collection, which triggers a lazy load
    # SQLAlchemy can't service from this async context (MissingGreenlet).
    if tag_ids:
        from models.finding import Tag
        from models.associations import EngagementTag
        tag_result = await db.execute(select(Tag.id).where(Tag.id.in_(tag_ids)))
        for tid in [r[0] for r in tag_result.all()]:
            db.add(EngagementTag(engagement_id=new_engagement.id, tag_id=tid))

    # Auto-create phases for non-PROPOSED engagements
    if new_engagement.status != status_roles.ENGAGEMENT_PIPELINE:
        await auto_create_default_phases(db, new_engagement)

    await db.commit()
    await db.refresh(new_engagement)
    
    # Log activity
    await create_activity_log(
        db,
        engagement_id=new_engagement.id,
        user_id=current_user.id,
        action="created_engagement",
        resource_type="engagement",
        resource_id=new_engagement.id,
        resource_name=new_engagement.name,
        details=f"Engagement initialized: {new_engagement.name}"
    )
    initial_ids = {a["user_id"] for a in assignments_data} if assignments_data else set(user_ids or [])
    await _log_team_changes(db, new_engagement, current_user.id, added=initial_ids, removed=set())
    # The initial team hears about it as a later addition would (best-effort,
    # like the update route's notifications).
    try:
        from utils.collaboration import create_notification
        for uid in initial_ids - {current_user.id}:
            await create_notification(
                db=db,
                user_id=uid,
                event_type="engagement_assigned",
                title=f"Added to {new_engagement.name}",
                message=f"{current_user.full_name or current_user.username} added you to this engagement",
                link=resource_link("engagement", new_engagement.id, new_engagement.id),
                actor_id=current_user.id,
                engagement_id=new_engagement.id,
            )
        await db.commit()
    except Exception:
        await db.rollback()
        logger.warning("Initial-team notifications failed for engagement %s", new_engagement.id, exc_info=True)

    # Reload with relationships
    return await get_engagement(new_engagement.id, db, current_user)

@router.put("/{engagement_id}", response_model=EngagementResponse)
async def update_engagement(
    engagement_id: str,
    engagement_data: EngagementUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update an engagement."""
    result = await db.execute(
        select(Engagement)
        .options(selectinload(Engagement.assigned_users))
        .where(Engagement.id == engagement_id)
    )
    engagement = result.scalar_one_or_none()
    
    if not engagement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")
    
    # A team-only change (the team dialog) needs engagement_manage_members,
    # checked below; it doesn't also need engagement_edit.
    _TEAM_FIELDS = {"assignments", "assigned_user_ids"}
    sent = engagement_data.model_fields_set
    if not (sent and sent <= _TEAM_FIELDS):
        await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_EDIT, db,
                                      action="modify this engagement")
    is_admin = writes_every_engagement(current_user)
    can_override = await has_global_permission(current_user, Permission.OVERRIDE_ENGAGEMENT_WORKFLOW, db)

    # GHSA-2gmw-jf4c-8q5g: COMPLETED is a terminal state. Once an engagement
    # is signed off, only holders of override_engagement_workflow may modify any field, including
    # reopening the status — this blocks both post-signoff tampering and the
    # one-shot reopen-edit-recomplete cover-up. (override_engagement_workflow)
    if engagement.status == status_roles.ENGAGEMENT_TERMINAL and not can_override:
        logger.warning(
            "Blocked update on COMPLETED engagement %s by user %s",
            engagement.id, current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Engagement is locked: status is COMPLETED. Ask an administrator to reopen it before editing.",
        )

    update_data = engagement_data.model_dump(exclude_unset=True)
    # Request modifiers, not columns.
    shift_phases_days = update_data.pop("shift_phases_days", None)
    expected_dates = {
        col: update_data.pop(key)
        for key, col in (("expected_start_date", "start_date"), ("expected_end_date", "end_date"))
        if key in update_data
    }
    if expected_dates:
        # Conditional write (Planning's Undo): only while the engagement still
        # has the dates the caller set, so a later change (a colleague's, or
        # another tab's) isn't silently overwritten. Lock the row so the check
        # and the write can't interleave with another save.
        await db.execute(select(Engagement.id).where(Engagement.id == engagement_id).with_for_update())
        await db.refresh(engagement, ["start_date", "end_date"])
        for col, expected in expected_dates.items():
            if _naive(getattr(engagement, col)) != _naive(expected):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This engagement's dates have changed since then; reload to see the current dates.",
                )

    # Status workflow: non-admins follow ALLOWED_TRANSITIONS (no skipping
    # straight to COMPLETED, back only one stage); override_engagement_workflow bypasses.
    if update_data.get("status") is not None and not can_override:
        from utils.engagement_status import ALLOWED_TRANSITIONS, transition_allowed
        if not transition_allowed(engagement.status, update_data["status"]):
            allowed = sorted(s.value for s in ALLOWED_TRANSITIONS.get(engagement.status, set()))
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Can't move this engagement from {engagement.status.value} to "
                    f"{getattr(update_data['status'], 'value', update_data['status'])}. "
                    f"Allowed next statuses: {', '.join(allowed) or 'none'}."
                ),
            )

    if "allowed_score_models" in update_data or "default_score_model" in update_data:
        await assert_engagement_policy_allowed(
            db,
            update_data.get("allowed_score_models", engagement.allowed_score_models),
            update_data.get("default_score_model", engagement.default_score_model),
            prev_allowed=engagement.allowed_score_models,
            prev_default=engagement.default_score_model,
        )

    # Enforce the same global name uniqueness on rename (excluding self).
    # Required columns can't be cleared: an explicit null used to be coerced
    # to "" and saved (then the response failed validation: a 500 with the
    # engagement renamed to nothing).
    for _req in ("name", "client_name", "engagement_type", "status"):
        if _req in update_data and (update_data[_req] is None or (isinstance(update_data[_req], str) and not update_data[_req].strip())):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"'{_req}' can't be empty.")
    # client_id "" means "no client" (a form's cleared select), not a client
    # id that doesn't exist (which failed the foreign key with a 500).
    if update_data.get("client_id") == "":
        update_data["client_id"] = None

    if "name" in update_data:
        _new_name = update_data["name"].strip()
        update_data["name"] = _new_name
        if (await db.execute(
            select(Engagement.id).where(
                func.lower(Engagement.name) == _new_name.lower(),
                Engagement.id != engagement_id,
            ).limit(1)
        )).scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="An engagement with this name already exists.")

    user_ids = update_data.pop("assigned_user_ids", None)
    assignments_data = update_data.pop("assignments", None)
    # Validate/apply custom fields separately (full-replace on save).
    if "custom_fields" in update_data:
        engagement.custom_fields = await validate_custom_fields(
            "engagement", update_data.pop("custom_fields"), db
        )
    # tag_ids semantics: None = don't touch, [] = clear all, [...] = replace.
    # Sentinel object distinguishes "field absent" from "explicit empty list".
    _TAG_NOT_SET = object()
    tag_ids = update_data.pop("tag_ids", _TAG_NOT_SET)

    # GHSA-rh65-78qj-3mg2: moving an engagement to another client (or
    # clearing it) needs manage_clients unless the caller writes every
    # engagement. A form that resends the current client is no change; a real
    # change is refused rather than silently dropped.
    if "client_id" in update_data and update_data["client_id"] != engagement.client_id \
            and not is_admin \
            and not await has_global_permission(current_user, Permission.MANAGE_CLIENTS, db):
        raise permission_denied(Permission.MANAGE_CLIENTS, "move this engagement to another client")

    # GHSA-2778-7vvg-h9x9: rewriting the engagement team is gated by a separate
    # permission; engagement_edit alone is not enough.
    if user_ids is not None or assignments_data is not None:
        await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_MANAGE_MEMBERS, db,
                                      action="change team membership")

    if assignments_data is not None or user_ids is not None:
        await _validate_assignments(db, assignments_data, user_ids)

    # Capture old status before applying updates (for notification)
    old_eng_status = engagement.status if engagement.status else None

    # Client link validation on update — same rule as create: if client_id
    # is being set to a value, that value must reference a real Client.
    if update_data.get("client_id"):
        from models.client import Client
        client_result = await db.execute(select(Client).where(Client.id == update_data["client_id"]))
        client_obj = client_result.scalar_one_or_none()
        if client_obj is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Client not found: {update_data['client_id']}",
            )
        update_data["client_name"] = client_obj.name
    
    # Capture old assigned user IDs BEFORE processing changes
    old_assigned_user_ids = set()
    if engagement.assigned_users:
        old_assigned_user_ids = {u.id for u in engagement.assigned_users}
    
    # Capture change summary before applying updates
    change_details = build_change_summary(engagement, update_data, label=f"Updated engagement '{engagement.name}'")
    # Structured changes for automation matching (GHSA-88hm follow-up).
    changes = compute_changes_dict(engagement, update_data)
    team_changed = assignments_data is not None or user_ids is not None
    if team_changed:
        change_details += ", team assignments updated"
    
    # Strip timezone info from dates (asyncpg requires naive datetimes for DateTime columns)
    for date_field in ('start_date', 'end_date'):
        if date_field in update_data and update_data[date_field] and hasattr(update_data[date_field], 'tzinfo') and update_data[date_field].tzinfo:
            update_data[date_field] = wall_clock(update_data[date_field])

    old_start, old_end = engagement.start_date, engagement.end_date
    for field, value in update_data.items():
        setattr(engagement, field, value)

    engagement.updated_by = current_user.id

    # Phases still in their automatic layout follow the new date range.
    realigned = await realign_auto_phases(db, engagement_id, old_start, old_end, engagement.start_date, engagement.end_date)
    # A move (shift_phases_days): phases someone adjusted keep their layout and
    # move by the same number of days, in this same transaction.
    dates_changed = (_naive(old_start), _naive(old_end)) != (_naive(engagement.start_date), _naive(engagement.end_date))
    if shift_phases_days and dates_changed and not realigned:
        shifted = 0
        for ph in (await db.execute(
            select(EngagementPhase).where(EngagementPhase.engagement_id == engagement_id)
        )).scalars().all():
            if ph.planned_start or ph.planned_end:
                delta = timedelta(days=shift_phases_days)
                ph.planned_start = ph.planned_start + delta if ph.planned_start else None
                ph.planned_end = ph.planned_end + delta if ph.planned_end else None
                shifted += 1
        if shifted:
            change_details += f", {shifted} phase(s) moved with it"
    
    # Track new user IDs for notifications
    new_assigned_user_ids: set = set()
    
    if assignments_data is not None:
        # Remove old assignments
        await db.execute(
            select(EngagementAssignment).where(EngagementAssignment.engagement_id == engagement_id)
        )
        # We'll actually just delete them and recreate
        from sqlalchemy import delete
        await db.execute(delete(EngagementAssignment).where(EngagementAssignment.engagement_id == engagement_id))
        
        for assign in assignments_data:
            new_assign = EngagementAssignment(
                engagement_id=engagement_id,
                user_id=assign["user_id"],
                role_id=assign["role_id"]
            )
            db.add(new_assign)
            new_assigned_user_ids.add(assign["user_id"])
            
    elif user_ids is not None:
        # Backward compatibility
        from sqlalchemy import delete
        await db.execute(delete(EngagementAssignment).where(EngagementAssignment.engagement_id == engagement_id))
        for uid in user_ids:
            new_assign = EngagementAssignment(
                engagement_id=engagement_id,
                user_id=uid
            )
            db.add(new_assign)
            new_assigned_user_ids.add(uid)

    # Replace tags iff caller sent tag_ids (even empty list clears them).
    # Same reason as create: bypass the ORM relationship diff and touch
    # the join table directly so async greenlet doesn't trip.
    if tag_ids is not _TAG_NOT_SET and tag_ids is not None:  # null = leave the tags alone
        from sqlalchemy import delete as _sa_delete
        from models.finding import Tag
        from models.associations import EngagementTag
        await db.execute(
            _sa_delete(EngagementTag).where(EngagementTag.engagement_id == engagement_id)
        )
        if tag_ids:
            tag_result = await db.execute(select(Tag.id).where(Tag.id.in_(tag_ids)))
            for tid in [r[0] for r in tag_result.all()]:
                db.add(EngagementTag(engagement_id=engagement_id, tag_id=tid))

    # Auto-create phases when promoting from PROPOSED (and no phases exist
    # yet), in the same commit as the update.
    if (
        old_eng_status == status_roles.ENGAGEMENT_PIPELINE
        and engagement.status != status_roles.ENGAGEMENT_PIPELINE
    ):
        existing = await db.execute(
            select(EngagementPhase).where(EngagementPhase.engagement_id == engagement_id)
        )
        if not existing.scalars().first():
            await auto_create_default_phases(db, engagement)

    await db.commit()
    await db.refresh(engagement)
    
    # Log activity
    await create_activity_log(
        db,
        engagement_id=engagement.id,
        user_id=current_user.id,
        action="updated_engagement",
        resource_type="engagement",
        resource_id=engagement.id,
        resource_name=engagement.name,
        details=change_details,
        extra_context={"changes": changes},
    )
    if team_changed:
        await _log_team_changes(
            db, engagement, current_user.id,
            added=new_assigned_user_ids - old_assigned_user_ids,
            removed=old_assigned_user_ids - new_assigned_user_ids,
        )

    # Notifications are best-effort: the update is saved, and a failed
    # notification mustn't turn that into a 500.
    try:
        # Notify team if engagement status changed
        new_eng_status = engagement.status if engagement.status else None
        if "status" in engagement_data.model_dump(exclude_unset=True) and old_eng_status != new_eng_status:
            from utils.collaboration import notify_engagement_users
            await notify_engagement_users(
                db=db,
                engagement_id=engagement.id,
                event_type="engagement_status_changed",
                title=f"Engagement status changed: {engagement.name}",
                message=f"{current_user.full_name or current_user.username} changed status from {old_eng_status} to {new_eng_status}",
                link=resource_link("engagement", engagement.id, engagement.id),
                actor_id=current_user.id,
            )

        # Notify newly added team members via persistent notifications
        if team_changed:
            from utils.collaboration import create_notification
            truly_new = new_assigned_user_ids - old_assigned_user_ids - {current_user.id}
            for uid in truly_new:
                await create_notification(
                    db=db,
                    user_id=uid,
                    event_type="engagement_assigned",
                    title=f"Added to {engagement.name}",
                    message=f"{current_user.full_name or current_user.username} added you to this engagement",
                    link=resource_link("engagement", engagement.id, engagement.id),
                    actor_id=current_user.id,
                    engagement_id=engagement.id,
                )

            # Notify removed team members
            removed = old_assigned_user_ids - new_assigned_user_ids - {current_user.id}
            for uid in removed:
                await create_notification(
                    db=db,
                    user_id=uid,
                    event_type="engagement_removed",
                    title=f"Removed from {engagement.name}",
                    message=f"{current_user.full_name or current_user.username} removed you from this engagement",
                    actor_id=current_user.id,
                    engagement_id=engagement.id,
                )
        await db.commit()
    except Exception:
        logger.warning("Engagement-update notifications failed for %s", engagement.id, exc_info=True)
        await db.rollback()

    # Reload with relationships
    return await get_engagement(engagement_id, db, current_user)


@router.delete("/{engagement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_engagement(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete an engagement."""
    result = await db.execute(select(Engagement).where(Engagement.id == engagement_id))
    engagement = result.scalar_one_or_none()
    
    if not engagement:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Engagement not found"
        )
    
    # Admins and team leads bypass; everyone else needs engagement_delete.
    # A write, so READ_ONLY_ADMIN gets no bypass (GHSA-9h56-fv6g-5x98: it
    # would erase the audit trail of every action taken under it).
    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_DELETE, db,
                                  action="delete this engagement")
    
    # Log activity before deletion
    engagement_name = engagement.name
    engagement_id_val = engagement.id
    from utils.storage_cleanup import engagement_object_keys
    from utils.storage_tx import delete_after_commit
    for key in await engagement_object_keys(db, engagement_id_val):
        delete_after_commit(db, key)  # objects go only if the delete commits
    from utils.versioning import sweep_engagement_versions
    await sweep_engagement_versions(db, engagement_id_val)
    await db.delete(engagement)
    await db.commit()

    # Logged once the delete is committed (see create_activity_log). The
    # engagement row is gone, so the entry carries no engagement_id (the FK
    # would fail) and keeps the id in origin_engagement_id for the admin
    # deleted-engagement log view, as the SET NULL used to leave it.
    await create_activity_log(
        db,
        engagement_id=None,
        origin_engagement_id=engagement_id_val,
        user_id=current_user.id,
        action="deleted_engagement",
        resource_type="engagement",
        resource_id=engagement_id_val,
        resource_name=engagement_name,
        details=f"Deleted engagement: {engagement_name}"
    )

    return None

@router.get("/{engagement_id}/evidence", response_model=Page[EvidenceResponse])
async def get_engagement_evidence(
    engagement_id: str,
    response: Response,
    page: listing.ListParams = Depends(listing.list_params()),
    reports_only: bool = Query(False, description="Only the files that are reports (an EngagementReport)."),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Evidence of an engagement (attached to it, or to one of its findings
    or test cases), newest first; every item unless ``limit`` is given. The
    total matching is in ``X-Total-Count``. ``q`` searches file name and
    description; ``reports_only`` keeps the report files (``report_id``
    names a file's report record). Sort by ``created_at``, ``original_filename``,
    ``file_size``, ``mime_type``, ``created_by_username``, ``context``
    (finding-attached last) or ``unresolved_thread_count``."""
    # Authorization logic same as get_engagement
    query = select(Engagement).where(Engagement.id == engagement_id)
    result = await db.execute(query)
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Engagement not found")
        
    # Check permissions
    await require_engagement_perm(current_user, engagement_id, Permission.EVIDENCE_VIEW, db, action="view evidence")

    # Fetch evidence: directly linked OR linked to any finding in this engagement
    # Fetch evidence: directly linked OR linked to any finding in this engagement
    from models.finding import Finding
    from models.testcase import TestCase
    from models.engagement_report import EngagementReport

    # Subquery to count unresolved threads for evidence
    unresolved_subquery = (
        select(Thread.resource_id, func.count(Thread.id).label("count"))
        .where(
            and_(
                Thread.resource_type == "evidence",
                Thread.is_resolved == False
            )
        )
        .group_by(Thread.resource_id)
        .subquery()
    )

    evidence_query = (
        select(
            Evidence,
            func.coalesce(unresolved_subquery.c.count, 0).label("unresolved_count"),
            User.username,
            User.full_name,
            User.profile_photo,
            Finding.title.label("finding_title"),
            TestCase.title.label("testcase_title"),
            EngagementReport.id.label("report_id"),
        )
        .outerjoin(unresolved_subquery, Evidence.id == unresolved_subquery.c.resource_id)
        .outerjoin(EngagementReport, EngagementReport.evidence_id == Evidence.id)
        .outerjoin(User, Evidence.created_by == User.id)
        .outerjoin(Finding, Evidence.finding_id == Finding.id)
        .outerjoin(TestCase, Evidence.testcase_id == TestCase.id)
    )
    filters = [
        (Evidence.engagement_id == engagement_id) |
        (Evidence.finding_id.in_(select(Finding.id).where(Finding.engagement_id == engagement_id))) |
        (Evidence.testcase_id.in_(select(TestCase.id).where(TestCase.engagement_id == engagement_id)))
    ]
    if page.q:
        filters.append(listing.search_clause(page.q, [Evidence.original_filename, Evidence.description]))
    if reports_only:
        filters.append(Evidence.id.in_(select(EngagementReport.evidence_id)))
    unresolved = func.coalesce(unresolved_subquery.c.count, 0)
    sortable = {
        "created_at": Evidence.created_at,
        "original_filename": func.lower(Evidence.original_filename),
        "file_size": Evidence.file_size,
        "mime_type": Evidence.mime_type,
        "created_by_username": func.lower(User.username),
        "unresolved_thread_count": unresolved,
        # Attached to a finding, or not (the Evidence table's Context column).
        "context": case((Evidence.finding_id.is_not(None), 1), else_=0),
    }
    rank = listing.search_rank(page.q, [Evidence.original_filename, Evidence.description]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=Evidence.id, rank=rank)
    rows = await listing.count_and_page(db, response, evidence_query.where(*filters), page,
                                        count_from=Evidence, filters=filters, order=order)
    
    # Combine evidence with count, username, and linked item titles
    results = []
    for evidence, count, username, full_name, profile_photo, finding_title, testcase_title, report_id in rows:
        evidence.report_id = report_id
        evidence.unresolved_thread_count = count
        evidence.created_by_username = username
        evidence.created_by_full_name = full_name
        evidence.created_by_profile_photo = profile_photo
        evidence.finding_title = finding_title
        evidence.testcase_title = testcase_title
        results.append(evidence)
        
    return listing.page(results, page)

@router.post("/{engagement_id}/evidence", status_code=status.HTTP_201_CREATED, response_model=EvidenceResponse)
async def upload_engagement_evidence(
    engagement_id: str,
    file: UploadFile = File(...),
    description: Optional[str] = Form(None, max_length=500),  # evidence.description is String(500)
    include_in_report: bool = Form(True),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Upload a general attachment for an engagement."""
    # Check if engagement exists and user has permission
    await require_engagement_perm(current_user, engagement_id, Permission.EVIDENCE_CREATE, db, action="upload to this engagement")

    from utils.evidence_upload import store_evidence
    new_evidence = await store_evidence(
        db, file, engagement_id=engagement_id, uploader=current_user,
        description=description, include_in_report=include_in_report,
    )

    # Log activity
    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="uploaded_evidence",
        resource_type="evidence",
        resource_id=new_evidence.id,
        resource_name=new_evidence.original_filename,
        details=f"Uploaded engagement attachment: {new_evidence.original_filename}"
    )
    
    return new_evidence


@router.get("/{engagement_id}/assignable-roles", response_model=List[EngagementRoleResponse])
async def list_assignable_roles(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The engagement roles the caller can hand out on this engagement: all
    of them, for anyone holding engagement_manage_members here (see
    _validate_assignments). The admin role list needs the global
    manage_engagement_roles, which a member manager usually lacks."""
    from models.engagement_role import EngagementRole
    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_MANAGE_MEMBERS, db,
                                  action="change team membership")
    rows = await db.execute(select(EngagementRole).order_by(EngagementRole.name, EngagementRole.id))
    return rows.scalars().all()


@router.get("/{engagement_id}/my-permissions", response_model=List[str])
async def get_my_engagement_permissions(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get the current user's permissions for a specific engagement."""
    from auth.rbac import engagement_permissions
    if await db.get(Engagement, engagement_id) is None:
        raise HTTPException(status_code=404, detail="Engagement not found")
    # Same answer has_engagement_perm gives one permission at a time (role
    # bypasses, the engagement role, the view-all tier), so the UI shows
    # exactly the actions the API will allow.
    return sorted(await engagement_permissions(current_user, engagement_id, db))


# ── Phase endpoints ──────────────────────────────────────────────

@router.get("/{engagement_id}/phases", response_model=List[EngagementPhaseResponse])
async def get_engagement_phases(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get phases for an engagement."""
    # Was ungated (any authenticated user could read any engagement's phases by
    # id). Gate on ENGAGEMENT_VIEW like the other engagement reads.
    if not await has_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_VIEW, db):
        raise permission_denied(Permission.ENGAGEMENT_VIEW, "view this engagement's phases")
    result = await db.execute(
        select(EngagementPhase)
        .where(EngagementPhase.engagement_id == engagement_id)
        .order_by(EngagementPhase.sort_order)
    )
    return result.scalars().all()


@router.post("/{engagement_id}/phases/generate", status_code=status.HTTP_201_CREATED, response_model=List[EngagementPhaseResponse])
async def generate_engagement_phases(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate default phases for an existing engagement that has none."""
    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_EDIT, db,
                                  action="generate engagement phases")

    # Verify engagement exists
    result = await db.execute(select(Engagement).where(Engagement.id == engagement_id))
    engagement = result.scalar_one_or_none()
    if not engagement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")

    # Check if phases already exist
    existing = await db.execute(
        select(EngagementPhase).where(EngagementPhase.engagement_id == engagement_id)
    )
    if existing.scalars().first():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Phases already exist for this engagement"
        )

    await auto_create_default_phases(db, engagement)
    await db.commit()
    await create_activity_log(
        db, engagement_id=engagement.id, user_id=current_user.id,
        action="generated_phases", resource_type="engagement", resource_id=engagement.id,
        resource_name=engagement.name, details="Generated the default phases",
    )

    # Return the newly created phases
    result = await db.execute(
        select(EngagementPhase)
        .where(EngagementPhase.engagement_id == engagement_id)
        .order_by(EngagementPhase.sort_order)
    )
    return result.scalars().all()


@router.put("/{engagement_id}/phases", response_model=List[EngagementPhaseResponse])
async def update_engagement_phases(
    engagement_id: str,
    phases_data: List[EngagementPhaseUpdate],
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Bulk-update phase dates for an engagement."""
    await require_engagement_perm(current_user, engagement_id, Permission.ENGAGEMENT_EDIT, db,
                                  action="modify engagement phases")

    for phase_update in phases_data:
        sent = phase_update.model_fields_set
        conditional = bool(sent & {"expected_planned_start", "expected_planned_end"})
        query = select(EngagementPhase).where(
            EngagementPhase.id == phase_update.id,
            EngagementPhase.engagement_id == engagement_id,
        )
        if conditional:
            # Locked so the check and the write can't interleave with another save.
            query = query.with_for_update().execution_options(populate_existing=True)
        result = await db.execute(query)
        phase = result.scalar_one_or_none()
        if not phase:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Phase {phase_update.id} not found for this engagement"
            )
        # Conditional write (Planning's Undo): the phase must still have the
        # dates the caller set; a later change isn't silently overwritten.
        for field in ("planned_start", "planned_end"):
            if f"expected_{field}" in sent and \
                    _naive(getattr(phase, field)) != _naive(getattr(phase_update, f"expected_{field}")):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This phase's dates have changed since then; reload to see the current dates.",
                )
        # A field that's sent is applied, null included (clears the date);
        # one that's left out is unchanged.
        for field in ("planned_start", "planned_end"):
            if field in phase_update.model_fields_set:
                dt = getattr(phase_update, field)
                setattr(phase, field, wall_clock(dt))

    await db.commit()
    await create_activity_log(
        db, engagement_id=engagement_id, user_id=current_user.id,
        action="updated_phases", resource_type="engagement", resource_id=engagement_id,
        details=f"Updated the dates of {len(phases_data)} phase(s)",
    )

    # Return updated phases
    result = await db.execute(
        select(EngagementPhase)
        .where(EngagementPhase.engagement_id == engagement_id)
        .order_by(EngagementPhase.sort_order)
    )
    return result.scalars().all()


# ============ Engagement comparison ============

from schemas.client import EngagementCompareResponse, EngagementSummary  # noqa: E402


@router.get("/compare/summary", response_model=EngagementCompareResponse)
async def compare_engagements(
    a: str = Query(..., description="Engagement A id"),
    b: str = Query(..., description="Engagement B id"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Side-by-side metrics for two engagements + an aggregate delta (b - a).

    The delta covers totals only. Per-finding diff (which specific findings recurred,
    were resolved, or are net-new) is intentionally out of scope for this v1 — that
    needs a finding-fingerprint matcher we don't have yet.
    """
    if a == b:
        raise HTTPException(status_code=400, detail="Engagement A and B must be different")

    eng_result = await db.execute(select(Engagement).where(Engagement.id.in_([a, b])))
    eng_map = {e.id: e for e in eng_result.scalars().all()}
    if a not in eng_map or b not in eng_map:
        raise HTTPException(status_code=404, detail="Engagement not found")

    # The same read gate as opening the engagement (admin roles, VIEW_ALL,
    # or a role on it).
    from auth.rbac import can_view_engagement
    for eid in (a, b):
        if not await can_view_engagement(current_user.id, eid, db):
            raise HTTPException(status_code=404, detail="Engagement not found")

    from routers.clients import _build_engagement_summaries
    by_id = {s.id: s for s in await _build_engagement_summaries(set(), db, engagement_ids=[a, b])}

    sa, sb = by_id[a], by_id[b]
    sev_keys = set(sa.findings_by_severity) | set(sb.findings_by_severity)
    delta_severity = {
        k: sb.findings_by_severity.get(k, 0) - sa.findings_by_severity.get(k, 0)
        for k in sev_keys
    }
    delta = {
        "finding_count": sb.finding_count - sa.finding_count,
        "open_findings": sb.open_findings - sa.open_findings,
        "closed_findings": sb.closed_findings - sa.closed_findings,
        "by_severity": delta_severity,
        "mttr_days": (
            None if (sa.mttr_days is None or sb.mttr_days is None)
            else round(sb.mttr_days - sa.mttr_days, 2)
        ),
    }
    return EngagementCompareResponse(a=sa, b=sb, delta=delta)
