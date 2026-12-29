from fastapi import APIRouter, Depends, HTTPException, status, Query, UploadFile, File, Form, Header, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import defer, selectinload
from models.loaders import load, options
from sqlalchemy import case, func
from utils import listing
from schemas.page import Page
from typing import List, Optional
from datetime import date, datetime, timedelta
import logging
from database import get_db

from models.user import User
from utils import status_roles
from models.finding import Finding, Severity, Tag
from models.finding_status import FindingStatusDef
from scoring.registry import scoring_registry
from scoring.engine import evaluate as evaluate_score, ScoringError
from scoring.display import outcome_label
from utils.scoring_policy import assert_model_allowed
from schemas.finding import FINDING_LIST_OMITS, FindingCreate, FindingListItemResponse, FindingUpdate, FindingResponse
from schemas.evidence import EvidenceResponse
from utils.link_visibility import hide_unviewable_links, linked_record_view
from auth.dependencies import get_current_user
from auth.rbac import check_engagement_permission, has_engagement_perm, require_engagement_perm, require_owned_perm, scope_filter, sees_every_engagement, writes_every_engagement, permission_denied, read_only_blocks
from auth.permissions import has_global_permission, is_auditor
from models.permission import Permission
from utils.collaboration import create_activity_log, build_change_summary, compute_changes_dict
from utils.custom_fields import validate_custom_fields
from utils.versioning import create_version_snapshot
from utils.record_lifecycle import set_finding_status


logger = logging.getLogger(__name__)

from utils.audit_links import log_link_change
from utils.deep_links import resource_link

from schemas.user_ref import user_ref
from schemas.facets import CategoryFacets
from schemas.finding import AssetRemediation, RemediationSummary
from schemas.version import VersionDetail, VersionRestored, VersionSummary
from utils.versioning import get_version, list_versions, load_version

router = APIRouter(prefix="/findings", tags=["findings"])


def _status_sort_order():
    """Sort findings by their status's configured position, not its key."""
    return (select(FindingStatusDef.sort_order)
            .where(FindingStatusDef.key == Finding.status)
            .correlate(Finding).scalar_subquery())

def _finding_list_filters(current_user: User, engagement_id, severity, status, category, tag,
                          created_by, created_after, term, client_engs=None, created_before=None,
                          created_by_id=None) -> list:
    """The WHERE clauses of the findings list (shared with its facets).
    ``engagement_id`` is one id or several; ``client_engs`` is the client
    filter's engagement subquery (utils.list_scope.client_engagements);
    ``created_by`` is a username substring, ``created_by_id`` creator user
    ids (any of them)."""
    from sqlalchemy import String, cast
    from models.associations import FindingTag
    from utils.list_scope import as_list
    filters = []
    if engagement_ids := as_list(engagement_id):
        filters.append(Finding.engagement_id.in_(engagement_ids))
    if client_engs is not None:
        filters.append(Finding.engagement_id.in_(client_engs))
    if severity:
        filters.append(Finding.severity.in_(severity))
    if status:
        filters.append(Finding.status.in_(status))
    if category:
        filters.append(Finding.category.in_(category))
    if tag:
        filters.append(Finding.id.in_(select(FindingTag.finding_id).where(FindingTag.tag_id.in_(tag))))
    if created_by:
        filters.append(Finding.created_by.in_(
            select(User.id).where(User.username.ilike(listing.contains_pattern(created_by), escape="\\"))))
    if creator_ids := as_list(created_by_id):
        filters.append(Finding.created_by.in_(creator_ids))
    if created_after:
        filters.append(Finding.created_at >= datetime.combine(created_after, datetime.min.time()))
    if created_before:
        # Inclusive: through the end of that day (UTC), as the stats ranges.
        filters.append(Finding.created_at < datetime.combine(created_before + timedelta(days=1), datetime.min.time()))
    if term:
        filters.append(listing.search_clause(term, [
            Finding.title, Finding.description, cast(Finding.status, String), cast(Finding.severity, String)]))
    # Restrict to engagements where the caller's role can view these (same
    # rule as the single-item GET) for non-admins.
    if (clause := scope_filter(current_user, Finding.engagement_id, Permission.FINDING_VIEW)) is not None:
        filters.append(clause)
    return filters


_SEVERITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}


@router.get("", response_model=Page[FindingListItemResponse])
@hide_unviewable_links(FindingListItemResponse)
async def get_findings(
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    engagement_id: Optional[List[str]] = Query(None, description="Engagement ids; any of them."),
    client_id: Optional[List[str]] = Query(None, description="Client ids; any of them (see include_descendants)."),
    include_descendants: bool = Query(True, description="With client_id: also the sub-clients' engagements."),
    severity: Optional[List[Severity]] = Query(None),
    status: Optional[List[str]] = Query(None),
    category: Optional[List[str]] = Query(None),
    tag: Optional[List[str]] = Query(None, description="Tag ids; any of them."),
    created_by: Optional[str] = Query(None, max_length=100, description="Creator username contains."),
    created_by_id: Optional[List[str]] = Query(None, description="Creator user ids; any of them."),
    created_after: Optional[date] = Query(None, description="Created on or after this day (UTC)."),
    created_before: Optional[date] = Query(None, description="Created on or before this day (UTC)."),
    import_id: Optional[str] = Query(None, max_length=64, description="Only findings this scanner import created."),
    page: listing.ListParams = Depends(listing.list_params(default_limit=100)),
):
    """Findings matching the filters, paged; the total matching is in
    ``X-Total-Count``. ``q`` searches title, description, status and
    severity, best matches first. Sort by ``created_at`` (default, newest
    first), ``updated_at``, ``title``, ``severity``, ``status``,
    ``category``, ``cvss_score``, ``unresolved_thread_count``,
    ``created_by_username`` or ``cf:<custom field key>``."""
    # An explicit engagement the caller can't see is refused, not answered
    # with an empty list the UI can't tell from "none yet"; a hidden client
    # is a 404. Both only narrow the caller's scope.
    from utils.list_scope import as_list, check_count, client_engagements, engagement_refs, require_engagements
    engagement_id, client_id, created_by_id = as_list(engagement_id), as_list(client_id), as_list(created_by_id)
    check_count("engagement_id", engagement_id)
    check_count("client_id", client_id)
    check_count("created_by_id", created_by_id)
    await require_engagements(current_user, engagement_id, Permission.FINDING_VIEW, db, action="view findings in this engagement")
    client_engs = await client_engagements(current_user, client_id, include_descendants, db)
    from models.discussion import Thread

    unresolved = func.count(Thread.id).filter(Thread.is_resolved == False)
    query = select(
        Finding,
        User.username.label("creator_username"),
        User.full_name.label("creator_full_name"),
        User.profile_photo.label("creator_profile_photo"),
        unresolved.label("unresolved_count")
    ).outerjoin(
        Thread,
        (Thread.resource_type == "finding") & (Thread.resource_id == Finding.id)
    ).outerjoin(
        User,
        Finding.created_by == User.id
    ).options(selectinload(Finding.evidence), *options("FINDING"),
              *(defer(getattr(Finding, c)) for c in FINDING_LIST_OMITS)
              ).group_by(Finding.id, User.username, User.full_name, User.profile_photo)

    filters = _finding_list_filters(current_user, engagement_id, severity, status, category, tag,
                                    created_by, created_after, page.q, client_engs, created_before,
                                    created_by_id)
    if import_id:
        filters.append(Finding.import_id == import_id)
    query = query.where(*filters)

    sortable = {
        "created_at": Finding.created_at,
        "updated_at": Finding.updated_at,
        "title": func.lower(Finding.title),
        "status": _status_sort_order(),
        "category": func.lower(Finding.category),
        "cvss_score": Finding.cvss_score,
        "unresolved_thread_count": unresolved,
        "created_by_username": func.lower(User.username),
        "severity": case(*((Finding.severity == k, v) for k, v in _SEVERITY_RANK.items()), else_=5),
    }
    if page.sort_by and page.sort_by.startswith("cf:"):
        sortable[page.sort_by] = Finding.custom_fields[page.sort_by[3:]].as_string()
    rank = listing.search_rank(page.q, [Finding.title, Finding.description]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=Finding.id, rank=rank)
    rows = await listing.count_and_page(db, response, query, page, count_from=Finding,
                                        filters=filters, order=order)

    # Batch-load port_ids from FindingAsset join table for all findings
    finding_ids = [row[0].id for row in rows]
    port_ids_by_finding: dict[str, dict[str, list[str]]] = {}  # {finding_id: {asset_id: [port_ids]}}
    if finding_ids:
        from models.associations import FindingAsset
        fa_result = await db.execute(
            select(FindingAsset).where(FindingAsset.finding_id.in_(finding_ids))
        )
        for fa in fa_result.scalars().all():
            entry = port_ids_by_finding.setdefault(fa.finding_id, {})
            asset_entry = entry.setdefault(fa.asset_id, {"port_ids": None, "remediated": False, "remediated_at": None, "remediated_by": None})
            asset_entry["remediated"] = fa.remediated or False
            asset_entry["remediated_at"] = fa.remediated_at.isoformat() if fa.remediated_at else None
            asset_entry["remediated_by"] = fa.remediated_by
            if fa.port_ids:
                asset_entry["port_ids"] = fa.parsed_port_ids

    refs = await engagement_refs(db, (row[0].engagement_id for row in rows))
    findings_with_counts = []
    for finding, creator_username, creator_full_name, creator_profile_photo, unresolved_count in rows:
        finding_dict = FindingListItemResponse.model_validate(finding).model_dump()
        finding_dict.update(refs.get(finding.engagement_id, {}))
        finding_dict["unresolved_thread_count"] = unresolved_count or 0
        finding_dict["created_by_username"] = creator_username
        finding_dict["created_by_full_name"] = creator_full_name
        finding_dict["created_by_profile_photo"] = creator_profile_photo
        # Inject ATT&CK technique IDs
        finding_dict["attack_technique_ids"] = [at.technique_id for at in (finding.attack_techniques or [])]
        # Inject port_ids and remediation data into each asset
        asset_data_map = port_ids_by_finding.get(finding.id, {})
        for asset_dict in finding_dict.get("assets", []):
            data = asset_data_map.get(asset_dict["id"], {})
            asset_dict["port_ids"] = data.get("port_ids")
            asset_dict["remediated"] = data.get("remediated", False)
            asset_dict["remediated_at"] = data.get("remediated_at")
            asset_dict["remediated_by"] = data.get("remediated_by")
        findings_with_counts.append(FindingListItemResponse(**finding_dict))
    
    return listing.page(findings_with_counts, page)


@router.get("/facets", response_model=CategoryFacets)
async def get_finding_facets(
    engagement_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """What a paged findings list needs besides the page: the unfiltered
    total in scope (for "N of M") and the categories in use (filter options)."""
    # An explicit engagement the caller can't see is refused, not answered
    # with an empty list the UI can't tell from "none yet".
    if engagement_id:
        await require_engagement_perm(current_user, engagement_id, Permission.FINDING_VIEW, db, action="view findings in this engagement")
    filters = _finding_list_filters(current_user, engagement_id, None, None, None, None, None, None, None)
    total = (await db.execute(select(func.count()).select_from(Finding).where(*filters))).scalar_one()
    categories = (await db.execute(
        select(Finding.category).where(*filters, Finding.category.is_not(None), Finding.category != "")
        .distinct().order_by(Finding.category)
    )).scalars().all()
    return {"total": total, "categories": categories}


# ── Remediation Summary ───────────────────────────────────────────────

@router.get("/remediation-summary", response_model=RemediationSummary)
async def get_remediation_summary(
    engagement_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get remediation summary for an engagement. The Remediation page's only
    read, so it's gated on REMEDIATION_VIEW (the page's nav permission) as
    well as FINDING_VIEW on the engagement."""
    from auth.permissions import require_global_permission
    await require_global_permission(Permission.REMEDIATION_VIEW, current_user, db)
    from models.engagement import Engagement
    from models.cleanup_artifact import CleanupArtifact

    # Fetch engagement
    eng_result = await db.execute(select(Engagement).where(Engagement.id == engagement_id))
    engagement = eng_result.scalar_one_or_none()
    if not engagement:
        raise HTTPException(status_code=404, detail="Engagement not found")

    # Gate the bulk read on FINDING_VIEW (admins bypass) — matches get_finding.
    await require_engagement_perm(current_user, engagement_id, Permission.FINDING_VIEW, db)
    # Assets and cleanup artifacts are their own record types: show them only
    # to a caller who could open them (the counts stay, they name nothing).
    can_assets = await has_engagement_perm(current_user, engagement_id, Permission.ASSET_VIEW, db)
    can_cleanup = await has_engagement_perm(current_user, engagement_id, Permission.CLEANUP_VIEW, db)

    # Fetch findings for engagement with assets eager-loaded
    findings_result = await db.execute(
        select(Finding)
        .where(Finding.engagement_id == engagement_id)
        .options(selectinload(Finding.assets), selectinload(Finding.tags))
        .order_by(Finding.created_at.desc())
    )
    findings = findings_result.scalars().all()

    # Batch-load FindingAsset data for all findings
    finding_ids = [f.id for f in findings]
    fa_data: dict[str, list] = {}  # {finding_id: [{asset_id, remediated, ...}]}
    if finding_ids:
        fa_result = await db.execute(
            select(FindingAsset).where(FindingAsset.finding_id.in_(finding_ids))
        )
        for fa in fa_result.scalars().all():
            entry = {
                "asset_id": fa.asset_id,
                "remediated": fa.remediated or False,
                "remediated_at": fa.remediated_at.isoformat() if fa.remediated_at else None,
                "remediated_by": fa.remediated_by,
            }
            fa_data.setdefault(fa.finding_id, []).append(entry)

    # Load remediated_by usernames
    all_remediated_user_ids = set()
    for entries in fa_data.values():
        for e in entries:
            if e["remediated_by"]:
                all_remediated_user_ids.add(e["remediated_by"])
    remediators = {}
    if all_remediated_user_ids:
        user_result = await db.execute(select(User).where(User.id.in_(all_remediated_user_ids)))
        remediators = {u.id: u for u in user_result.scalars().all()}

    # Build per-finding data with remediation stats
    statuses = await status_roles.finding_statuses(db)
    by_status = {}
    by_severity = {}
    total_assets_all = 0
    remediated_assets_all = 0
    findings_data = []

    # Batch-load unresolved thread counts for all findings
    from models.discussion import Thread
    unresolved_counts: dict[str, int] = {}
    if finding_ids:
        thread_result = await db.execute(
            select(Thread.resource_id, func.count(Thread.id))
            .where(
                Thread.resource_type == "finding_remediation",
                Thread.resource_id.in_(finding_ids),
                Thread.is_resolved == False,
            )
            .group_by(Thread.resource_id)
        )
        for rid, cnt in thread_result.all():
            unresolved_counts[rid] = cnt

    for f in findings:
        status_val = f.status or statuses.initial
        severity_val = f.severity.value if f.severity else "INFO"
        by_status[status_val] = by_status.get(status_val, 0) + 1
        by_severity[severity_val] = by_severity.get(severity_val, 0) + 1

        fa_entries = fa_data.get(f.id, [])
        total_assets = len(fa_entries)
        remediated_count = sum(1 for e in fa_entries if e["remediated"])
        total_assets_all += total_assets
        remediated_assets_all += remediated_count

        # Build asset details for this finding
        asset_map = {a.id: a for a in f.assets}
        asset_details = []
        for e in fa_entries:
            a = asset_map.get(e["asset_id"])
            asset_details.append({
                "id": e["asset_id"],
                "name": a.name if a else "Unknown",
                "identifier": a.identifier if a else "",
                "asset_type": a.asset_type if a else "",
                "remediated": e["remediated"],
                "remediated_at": e["remediated_at"],
                **user_ref("remediated_by", remediators.get(e["remediated_by"]), e["remediated_by"]),
            })

        findings_data.append({
            "id": f.id,
            "title": f.title,
            "severity": severity_val,
            "status": status_val,
            "cvss_score": f.cvss_score,
            "score_outcome": outcome_label(f.score_model, f.score_inputs),
            "category": f.category,
            "created_at": f.created_at.isoformat(),
            "total_assets": total_assets,
            "remediated_assets": remediated_count,
            "remediation_pct": round((remediated_count / total_assets * 100), 1) if total_assets > 0 else 0,
            "assets": asset_details if can_assets else [],
            "tags": [{"id": t.id, "name": t.name, "color": t.color} for t in (f.tags or [])],
            "unresolved_thread_count": unresolved_counts.get(f.id, 0),
        })

    # Fetch cleanup artifacts
    ca_result = await db.execute(
        select(CleanupArtifact)
        .where(CleanupArtifact.engagement_id == engagement_id)
        .options(selectinload(CleanupArtifact.assets))
        .order_by(CleanupArtifact.created_at.desc())
    )
    cleanup_artifacts = ca_result.scalars().all() if can_cleanup else []

    return {
        "engagement": {"id": engagement.id, "name": engagement.name},
        "summary": {
            "total_findings": len(findings),
            "by_status": by_status,
            "by_severity": by_severity,
            "total_assets": total_assets_all,
            "remediated_assets": remediated_assets_all,
            "overall_remediation_pct": round((remediated_assets_all / total_assets_all * 100), 1) if total_assets_all > 0 else 0,
        },
        "findings": findings_data,
        "cleanup_artifacts": [
            {
                "id": ca.id,
                "title": ca.title,
                "artifact_type": ca.artifact_type,
                "status": ca.status.value if ca.status else status_roles.CLEANUP_INITIAL.value,
                "location": ca.location,
                "description": ca.description,
                "cleanup_notes": ca.cleanup_notes,
                "cleaned_at": ca.cleaned_at.isoformat() if ca.cleaned_at else None,
                "linked_assets": [
                    {"id": a.id, "name": a.name, "identifier": a.identifier, "asset_type": a.asset_type}
                    for a in (ca.assets or [] if can_assets else [])
                ],
            }
            for ca in cleanup_artifacts
        ],
    }

async def _finding_detail(db: AsyncSession, finding_id: str, viewer: Optional[User] = None) -> FindingResponse:
    """The full finding response (creator, assets with port/remediation
    data, technique ids, unresolved thread count). GET and PUT both return
    it, so an update response matches what a re-fetch shows. With
    ``viewer`` it also enforces finding_view."""
    result = await db.execute(
        select(Finding, User.username, User.full_name, User.profile_photo)
        .outerjoin(User, Finding.created_by == User.id)
        .where(Finding.id == finding_id)
        .options(selectinload(Finding.evidence), *options("FINDING"))
        # The session keeps objects across commit (expire_on_commit=False):
        # after an update, reload the row and its links rather than reuse
        # what's already in the identity map.
        .execution_options(populate_existing=True)
    )
    row = result.first()
    
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding not found"
        )
    
    finding, creator_username, creator_full_name, creator_profile_photo = row

    if viewer is not None:
        await require_engagement_perm(viewer, finding.engagement_id, Permission.FINDING_VIEW, db, action="view findings")

    # Count unresolved discussion threads for this finding
    from models.discussion import Thread
    unresolved_count_result = await db.execute(
        select(func.count(Thread.id)).where(
            Thread.resource_type == "finding",
            Thread.resource_id == finding_id,
            Thread.is_resolved == False,
        )
    )
    unresolved_count = unresolved_count_result.scalar() or 0

    # Build response dict and inject port_ids from join table
    finding_dict = FindingResponse.model_validate(finding).model_dump()
    finding_dict["unresolved_thread_count"] = unresolved_count
    finding_dict["created_by_username"] = creator_username
    finding_dict["created_by_full_name"] = creator_full_name
    finding_dict["created_by_profile_photo"] = creator_profile_photo
    # Inject ATT&CK technique IDs
    finding_dict["attack_technique_ids"] = [at.technique_id for at in (finding.attack_techniques or [])]

    fa_result = await db.execute(
        select(FindingAsset).where(FindingAsset.finding_id == finding_id)
    )
    fa_rows = fa_result.scalars().all()
    asset_data_map = {}
    for fa in fa_rows:
        entry = {"port_ids": None, "remediated": fa.remediated or False, "remediated_at": fa.remediated_at.isoformat() if fa.remediated_at else None, "remediated_by": fa.remediated_by}
        if fa.port_ids:
            entry["port_ids"] = fa.parsed_port_ids
        asset_data_map[fa.asset_id] = entry
    for asset_dict in finding_dict.get("assets", []):
        data = asset_data_map.get(asset_dict["id"], {})
        asset_dict["port_ids"] = data.get("port_ids")
        asset_dict["remediated"] = data.get("remediated", False)
        asset_dict["remediated_at"] = data.get("remediated_at")
        asset_dict["remediated_by"] = data.get("remediated_by")

    return FindingResponse(**finding_dict)


@router.get("/{finding_id}", response_model=FindingResponse)
@hide_unviewable_links(FindingResponse)
async def get_finding(
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a specific finding by ID."""
    return await _finding_detail(db, finding_id, viewer=current_user)

from models.asset import Asset
from models.associations import FindingAsset


def _apply_scoring(data: dict, existing: Finding | None = None) -> None:
    """Authoritative server-side scoring.

    When ``score_inputs`` are present (the user used a scoring calculator),
    (re)compute severity / cvss_score / cvss_vector from the chosen ScoringModel
    and write them into ``data`` — so the computed rating, not a client-supplied
    one, is persisted, diffed, versioned, and fed to automation. When no inputs
    are supplied the finding keeps its manually set severity/CVSS (back-compat).

    ``existing`` supplies the current model when the user tweaks inputs without
    resending score_model (update path). Mutates ``data`` in place.
    """
    inputs = data.get("score_inputs")
    if not inputs:
        return
    model_id = data.get("score_model") or (existing.score_model if existing else None)
    if not model_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="score_inputs provided without a scoring model")
    model = scoring_registry.get(model_id)
    if model is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Unknown scoring model '{model_id}'")
    try:
        result = evaluate_score(model, inputs)
    except ScoringError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Scoring failed: {exc}")
    data["score_model"] = model_id
    data["severity"] = Severity(result.severity)
    data["cvss_score"] = result.score
    data["cvss_vector"] = result.vector
    data["score_inputs"] = result.inputs


async def _intel_item_for_new_finding(intel_item_id: str, current_user: User, db: AsyncSession):
    from auth.permissions import require_global_permission
    from models.intel_item import IntelItem
    await require_global_permission(Permission.INTEL_EDIT, current_user, db)
    item = await db.get(IntelItem, intel_item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Intel item not found")
    return item


@router.post("", response_model=FindingResponse, status_code=status.HTTP_201_CREATED)
@hide_unviewable_links(FindingResponse)
async def create_finding(
    finding_data: FindingCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new finding for an engagement. Optionally link assets, tags, and a test case during creation."""
    await require_engagement_perm(current_user, finding_data.engagement_id, Permission.FINDING_CREATE, db,
                                  action="create findings")

    # Extract asset_ids, tag_ids, testcase_id, and attack_technique_ids
    asset_ids = finding_data.asset_ids
    asset_port_ids = finding_data.asset_port_ids or {}
    tag_ids = finding_data.tag_ids
    testcase_id = finding_data.testcase_id
    attack_technique_ids = finding_data.attack_technique_ids
    finding_dict = finding_data.model_dump(exclude={"asset_ids", "asset_port_ids", "tag_ids", "testcase_id",
                                                    "attack_technique_ids", "template_id", "intel_item_id"})
    # Enforce the engagement's scoring policy, then authoritatively score.
    if finding_data.score_model:
        await assert_model_allowed(db, finding_data.engagement_id, finding_data.score_model)
    _apply_scoring(finding_dict)

    # The template it was made from (recurring-finding analytics). Only one
    # the caller can see: the picker's own visibility rule, so the id can't
    # probe for drafts.
    source_template_id = None
    if finding_data.template_id:
        from routers.templates import _get_visible_template
        try:
            source_template_id = (await _get_visible_template(finding_data.template_id, db, current_user)).id
        except HTTPException:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Finding template not found")

    # Made from an intel item: linking it needs intel_edit (the link route's
    # gate); the item must exist. Linked in the same commit as the finding.
    source_intel = None
    if finding_data.intel_item_id:
        source_intel = await _intel_item_for_new_finding(finding_data.intel_item_id, current_user, db)

    from utils.template_revisions import current_revision_number
    new_finding = Finding(
        **finding_dict,
        source_template_id=source_template_id,
        source_template_revision=await current_revision_number(db, "finding", source_template_id),
        created_by=current_user.id
    )
    statuses = await status_roles.finding_statuses(db)
    set_finding_status(new_finding, statuses.initial, statuses, is_new=True)
    new_finding.custom_fields = await validate_custom_fields("finding", finding_data.custom_fields, db)

    # Add assets if provided — only assets in the SAME engagement; foreign
    # ids are silently dropped from the .in_() filter.
    if asset_ids:
        asset_result = await db.execute(
            select(Asset).where(
                Asset.id.in_(asset_ids),
                Asset.engagement_id == new_finding.engagement_id,
            )
        )
        new_finding.assets = asset_result.scalars().all()

    # Add tags if provided (Tag has no engagement_id — intentionally global)
    if tag_ids:
        tag_result = await db.execute(select(Tag).where(Tag.id.in_(tag_ids)))
        new_finding.tags = tag_result.scalars().all()

    # Link to test case if provided — must be in the same engagement
    if testcase_id:
        from models.testcase import TestCase as TC
        tc_result = await db.execute(
            select(TC).where(
                TC.id == testcase_id,
                TC.engagement_id == new_finding.engagement_id,
            )
        )
        tc = tc_result.scalar_one_or_none()
        if tc:
            new_finding.testcases = [tc]

    # Add ATT&CK techniques if provided
    if attack_technique_ids:
        from models.associations import FindingAttackTechnique
        new_finding.attack_techniques = [
            FindingAttackTechnique(technique_id=tid) for tid in dict.fromkeys(attack_technique_ids)
        ]

    db.add(new_finding)
    await db.flush()

    if source_intel is not None:
        from models.associations import IntelItemFinding
        from models.intel_item import IntelReviewStatus
        db.add(IntelItemFinding(intel_item_id=source_intel.id, finding_id=new_finding.id))
        if source_intel.review_status == IntelReviewStatus.NEW:  # acted on: reviewed
            source_intel.review_status = IntelReviewStatus.REVIEWED
            source_intel.reviewed_by, source_intel.reviewed_at = current_user.id, datetime.utcnow()

    # Port ids on the join rows, in the same commit as the finding.
    if asset_port_ids:
        from utils.asset_ports import own_port_ids
        for aid, pids in asset_port_ids.items():
            if pids:
                await db.execute(
                    FindingAsset.__table__.update()
                    .where(FindingAsset.finding_id == new_finding.id, FindingAsset.asset_id == aid)
                    .values(port_ids=await own_port_ids(db, aid, pids))
                )
    await db.commit()

    
    # Reload with evidence, assets and tags so we can pass tags to automation
    result = await db.execute(
        select(Finding)
        .where(Finding.id == new_finding.id)
        .options(selectinload(Finding.evidence), *options("FINDING"))
    )
    new_finding = result.scalar_one()

    # Log activity
    await create_activity_log(
        db,
        engagement_id=finding_data.engagement_id,
        user_id=current_user.id,
        action="created_finding",
        resource_type="finding",
        resource_id=new_finding.id,
        resource_name=new_finding.title,
        details=f"Created finding: {new_finding.title}",
        extra_context={
            "severity": new_finding.severity.value if new_finding.severity else None,
            "status": new_finding.status,
            "cvss_score": float(new_finding.cvss_score) if new_finding.cvss_score is not None else None,
            "tags": [t.name.lower() for t in (new_finding.tags or [])],
        },
    )
    if source_intel is not None:
        from routers.intel import _notify_intel_change
        await _notify_intel_change()

    # Notify engagement team about the new finding. Best-effort: the finding
    # is saved; a failed notification mustn't turn that into a 500.
    from utils.collaboration import notify_engagement_users
    try:
        await notify_engagement_users(
            db=db,
            engagement_id=finding_data.engagement_id,
            event_type="finding_created",
            title=f"New finding: {new_finding.title}",
            message=f"{current_user.full_name or current_user.username} created a {new_finding.severity.value} finding",
            link=resource_link("finding", new_finding.id, finding_data.engagement_id),
            actor_id=current_user.id,
        )
        await db.commit()
    except Exception:
        logger.warning("New-finding notification failed for %s", new_finding.id, exc_info=True)
        await db.rollback()

    return new_finding

async def _require_finding_edit(finding: Finding, current_user: User, db: AsyncSession) -> tuple[bool, bool]:
    """Owner -> FINDING_EDIT, otherwise FINDING_EDIT_ANY. Returns
    (can_override_workflow, is_owner) for the status-transition rules."""
    await require_owned_perm(current_user, finding.engagement_id, finding.created_by,
                             Permission.FINDING_EDIT, Permission.FINDING_EDIT_ANY, db, action="modify this finding")
    can_override = await has_global_permission(current_user, Permission.OVERRIDE_ENGAGEMENT_WORKFLOW, db)
    return can_override, finding.created_by == current_user.id


async def _assert_status_change_allowed(
    db: AsyncSession, finding: Finding, new_status: str, *, is_admin: bool, is_owner: bool, user_id: str,
    statuses: status_roles.FindingStatuses,
) -> None:
    """Rules for moving a finding to ``new_status`` (shared by update and
    version restore)."""
    if new_status not in statuses:
        raise HTTPException(status_code=400, detail=f"Unknown finding status '{new_status}'")
    # Two-person rule: a finding's author cannot self-attest the terminal-state
    # transitions that downstream reports + dashboards treat as reviewed work.
    # Holders of override_engagement_workflow (admins; the Team Leads group by
    # default) still can.
    if (
        is_owner
        and not is_admin
        and new_status in statuses.no_self_attest
    ):
        logger.warning(
            "Blocked self-attestation on finding %s by author %s: status→%s",
            finding.id, user_id, new_status,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Finding authors cannot set their own finding to {statuses.label(new_status)}. A separate reviewer must make that status change.",
        )

    # Peer-review gate: when enabled, a finding needs enough non-author approvals
    # before it can transition to VERIFIED — enforced for everyone (leads/admins
    # included), since the point is to gate the verify action itself.
    if new_status in statuses.needs_peer_review and finding.status not in statuses.needs_peer_review:
        from utils.peer_review import assert_finding_verifiable
        await assert_finding_verifiable(db, finding)


@router.put("/{finding_id}", response_model=FindingResponse)
@hide_unviewable_links(FindingResponse)
async def update_finding(
    finding_id: str,
    finding_data: FindingUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update a finding."""
    result = await db.execute(
        select(Finding)
        .where(Finding.id == finding_id)
        .options(selectinload(Finding.evidence), *options("FINDING"))
    )
    finding = result.scalar_one_or_none()
    
    if not finding:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding not found"
        )
    
    # Check permissions using RBAC with ANY model
    is_admin, is_owner = await _require_finding_edit(finding, current_user, db)

    # Update fields
    update_data = finding_data.model_dump(exclude_unset=True, exclude={"asset_ids", "asset_port_ids", "tag_ids",
                                                                       "attack_technique_ids", "template_id"})

    # A template applied on the edit page re-links the finding to it, as the
    # create form's template_id does (the same visibility rule, so the id
    # can't probe for drafts).
    relinked_template = None
    if finding_data.template_id:
        from routers.templates import _get_visible_template
        try:
            relinked_template = await _get_visible_template(finding_data.template_id, db, current_user)
        except HTTPException:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Finding template not found")

    # Validate/apply custom fields separately (full-replace on save).
    if "custom_fields" in update_data:
        finding.custom_fields = await validate_custom_fields(
            "finding", update_data.pop("custom_fields"), db
        )

    # Enforce the engagement's scoring policy on an explicit model change, then
    # authoritatively (re)score. Done before the change-summary / version snapshot
    # below so the computed values are diffed and versioned. Resending the
    # finding's current model is not a change: a score made under a model the
    # policy has since dropped stays editable (the UI flags it for rescoring).
    if update_data.get("score_model") and update_data["score_model"] != finding.score_model:
        await assert_model_allowed(db, finding.engagement_id, update_data["score_model"])
    # A calculator-scored finding edited by hand (severity / CVSS / vector /
    # model changed without new inputs) is now manually scored: drop the
    # stored inputs, which no longer describe the score and would show (and
    # re-score to) the old values in the calculator.
    if finding.score_inputs and not update_data.get("score_inputs") and any(
        k in update_data and update_data[k] != getattr(finding, k)
        for k in ("severity", "cvss_score", "cvss_vector", "score_model")
    ):
        update_data["score_inputs"] = None
    _apply_scoring(update_data, existing=finding)

    # Only an actual transition is gated: the edit form resends the current
    # status with every save, so an author fixing a typo in their own VERIFIED
    # finding was refused as "self-attesting" a status it already had.
    statuses = await status_roles.finding_statuses(db)
    if "status" in update_data and update_data["status"] != finding.status:
        await _assert_status_change_allowed(
            db, finding, update_data["status"], is_admin=is_admin, is_owner=is_owner, user_id=current_user.id,
            statuses=statuses,
        )

    # Capture old status before applying updates (for notification)
    old_status = finding.status

    # Capture change summary before applying updates
    change_details = build_change_summary(finding, update_data, label=f"Updated finding '{finding.title}'")
    # Structured changes dict for automation matching (GHSA-88hm follow-up).
    # Must be computed against the *pre-setattr* state, same as build_change_summary.
    changes = compute_changes_dict(finding, update_data)
    if finding_data.asset_ids is not None:
        change_details += ", linked assets updated"
    if finding_data.tag_ids is not None:
        change_details += ", tags updated"
    if finding_data.attack_technique_ids is not None:
        change_details += ", ATT&CK techniques updated"
    if relinked_template is not None:
        change_details += f", template '{relinked_template.title}' applied"

    # Snapshot current state before applying changes
    await create_version_snapshot(db, finding, "finding", update_data, current_user.id)

    # An approval vouches for the content the reviewer saw. Editing what they
    # judged withdraws it, or "N peer approvals" would cover text nobody
    # reviewed. (CHANGES_REQUESTED verdicts are kept as the record.)
    from utils.peer_review import withdraw_approvals_if_reviewed_changed
    await withdraw_approvals_if_reviewed_changed(db, finding.id, changes.keys())

    new_status_val = update_data.pop("status", None)
    for field, value in update_data.items():
        setattr(finding, field, value)
    if new_status_val is not None:
        set_finding_status(finding, new_status_val, statuses)
        update_data["status"] = new_status_val

    finding.updated_by = current_user.id
    if relinked_template is not None:
        from utils.template_revisions import current_revision_number
        finding.source_template_id = relinked_template.id
        finding.source_template_revision = await current_revision_number(db, "finding", relinked_template.id)

    # Update assets if provided — only assets in the SAME engagement; foreign
    # ids are silently dropped from the .in_() filter.
    if finding_data.asset_ids is not None:
        asset_result = await db.execute(
            select(Asset).where(
                Asset.id.in_(finding_data.asset_ids),
                Asset.engagement_id == finding.engagement_id,
            )
        )
        finding.assets = asset_result.scalars().all()

    # Update tags if provided
    if finding_data.tag_ids is not None:
        tag_result = await db.execute(select(Tag).where(Tag.id.in_(finding_data.tag_ids)))
        finding.tags = tag_result.scalars().all()

    # Update ATT&CK techniques if provided
    if finding_data.attack_technique_ids is not None:
        from models.associations import FindingAttackTechnique
        # Replace entire set — delete old, add new
        finding.attack_techniques = [
            FindingAttackTechnique(technique_id=tid) for tid in dict.fromkeys(finding_data.attack_technique_ids)
        ]

    # Port ids on the join rows, in the same commit as the finding.
    if finding_data.asset_port_ids:
        await db.flush()
        from utils.asset_ports import own_port_ids
        for aid, pids in finding_data.asset_port_ids.items():
            await db.execute(
                FindingAsset.__table__.update()
                .where(FindingAsset.finding_id == finding.id, FindingAsset.asset_id == aid)
                .values(port_ids=await own_port_ids(db, aid, pids))
            )
    await db.commit()
    # Re-read with what the response shows (a plain refresh would leave the
    # relationships unloaded).
    finding = await load(db, Finding, finding.id, selectinload(Finding.evidence))
    
    # Reload with tags for automation context
    tags_result = await db.execute(
        select(Finding).where(Finding.id == finding.id).options(selectinload(Finding.tags))
    )
    finding_with_tags = tags_result.scalar_one()

    # Log activity
    await create_activity_log(
        db,
        engagement_id=finding.engagement_id,
        user_id=current_user.id,
        action="updated_finding",
        resource_type="finding",
        resource_id=finding.id,
        resource_name=finding.title,
        details=change_details,
        extra_context={
            "severity": finding.severity.value if finding.severity else None,
            "status": finding.status,
            "cvss_score": float(finding.cvss_score) if finding.cvss_score is not None else None,
            "tags": [t.name.lower() for t in (finding_with_tags.tags or [])],
            "changes": changes,
        },
    )

    # Notify finding creator if status changed
    new_status = finding.status
    if "status" in update_data and old_status != new_status:
        from utils.collaboration import create_notification
        if finding.created_by and finding.created_by != current_user.id:
            try:  # best-effort: the update is saved
                await create_notification(
                    db=db,
                    user_id=finding.created_by,
                    event_type="finding_status_changed",
                    title=f"Finding status updated: {finding.title}",
                    message=f"{current_user.full_name or current_user.username} changed status from {statuses.label(old_status)} to {statuses.label(new_status)}",
                    link=resource_link("finding", finding.id, finding.engagement_id),
                    actor_id=current_user.id,
                    engagement_id=finding.engagement_id,
                )
                await db.commit()
            except Exception:
                logger.warning("Status-change notification failed for %s", finding.id, exc_info=True)
                await db.rollback()
        if statuses.has_role(new_status, "notify_reviewers") and not statuses.has_role(old_status, "notify_reviewers"):
            from utils.peer_review import notify_finding_reviewers
            try:  # best-effort, like the author notification
                await notify_finding_reviewers(db, finding, current_user, statuses.label(new_status))
                await db.commit()
            except Exception:
                logger.warning("Review-request notification failed for %s", finding.id, exc_info=True)
                await db.rollback()

        # Lifecycle hook — plugins can subscribe for workflow automation
        # (e.g. push to Jira when a finding hits VERIFIED). finding.updated
        # already fires from create_activity_log but doesn't carry the
        # old/new transition; this event does.
        try:
            from utils.event_bus import event_bus
            await event_bus.emit("finding.status_changed", {
                "resource_id": finding.id,
                "resource_type": "finding",
                "engagement_id": finding.engagement_id,
                "user_id": current_user.id,
                "title": finding.title,
                "severity": finding.severity.value if finding.severity else None,
                "old_status": old_status,
                "new_status": new_status,
            })
        except Exception as _e:
            logger.warning(f"[findings] status_changed event emit error (non-fatal): {_e}")

    return await _finding_detail(db, finding.id)


# ── Per-Asset Remediation ─────────────────────────────────────────────

@router.post("/{finding_id}/assets/{asset_id}/remediate", response_model=AssetRemediation)
async def remediate_finding_asset(
    finding_id: str,
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark an affected asset as remediated for this finding (idempotent)."""
    return await _set_asset_remediation(finding_id, asset_id, True, db, current_user)


@router.post("/{finding_id}/assets/{asset_id}/reopen", response_model=AssetRemediation)
async def reopen_finding_asset(
    finding_id: str,
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mark an affected asset as not remediated for this finding (idempotent)."""
    return await _set_asset_remediation(finding_id, asset_id, False, db, current_user)


async def _set_asset_remediation(finding_id: str, asset_id: str, remediated: bool, db, current_user):
    """Set the state explicitly; setting the current state is a no-op. (A
    flip applied from a stale page undid a colleague's change, and a
    retried request undid itself.)"""
    from datetime import datetime
    result = await db.execute(
        select(FindingAsset).where(
            FindingAsset.finding_id == finding_id,
            FindingAsset.asset_id == asset_id
        )
    )
    fa = result.scalar_one_or_none()
    if not fa:
        raise HTTPException(status_code=404, detail="Finding-asset link not found")

    # Gate this write like update_finding: owner→FINDING_EDIT, else FINDING_EDIT_ANY.
    parent = await db.execute(select(Finding).where(Finding.id == finding_id))
    parent_finding = parent.scalar_one_or_none()
    if not parent_finding:
        raise HTTPException(status_code=404, detail="Finding not found")
    await _require_finding_edit(parent_finding, current_user, db)

    current = bool(fa.remediated)
    new_val = remediated
    changed = new_val != current
    if changed:
        fa.remediated = new_val
        fa.remediated_at = datetime.utcnow() if new_val else None
        fa.remediated_by = current_user.id if new_val else None
        await db.commit()

    # Build the response before any fire-and-forget work
    response = {
        "finding_id": finding_id,
        "asset_id": asset_id,
        "remediated": fa.remediated,
        "remediated_at": fa.remediated_at.isoformat() if fa.remediated_at else None,
        **user_ref("remediated_by", current_user if fa.remediated_by == current_user.id
                   else (await db.get(User, fa.remediated_by) if fa.remediated_by else None), fa.remediated_by),
    }

    # Log activity (non-fatal, will not crash the request)
    finding = await db.execute(select(Finding).where(Finding.id == finding_id)) if changed else None
    finding_obj = finding.scalar_one_or_none() if finding is not None else None
    if finding_obj:
        from models.asset import Asset as AssetModel
        asset_result = await db.execute(select(AssetModel).where(AssetModel.id == asset_id))
        asset_obj = asset_result.scalar_one_or_none()
        asset_name = asset_obj.name if asset_obj else asset_id
        action_verb = "remediated" if new_val else "unremediated"
        await create_activity_log(
            db,
            engagement_id=finding_obj.engagement_id,
            user_id=current_user.id,
            action=f"{action_verb}_asset",
            resource_type="finding",
            resource_id=finding_id,
            resource_name=finding_obj.title,
            details=f"Marked asset '{asset_name}' as {'remediated' if new_val else 'not remediated'} for finding '{finding_obj.title}'",
        )

    return response


# ── Version History ────────────────────────────────────────────────────

@router.get("/{finding_id}/versions", response_model=list[VersionSummary])
async def get_finding_versions(
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all versions for a finding (most recent first)."""
    # Verify finding exists
    result = await db.execute(select(Finding).where(Finding.id == finding_id))
    finding = result.scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")

    await require_engagement_perm(current_user, finding.engagement_id, Permission.FINDING_VIEW, db, action="view findings")

    return await list_versions(db, "finding", finding_id)


@router.get("/{finding_id}/versions/{version_id}", response_model=VersionDetail)
async def get_finding_version(
    finding_id: str,
    version_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the full snapshot of a specific version."""
    # Load the parent finding so we have an engagement_id to gate on.
    finding_result = await db.execute(select(Finding).where(Finding.id == finding_id))
    finding = finding_result.scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")

    await require_engagement_perm(current_user, finding.engagement_id, Permission.FINDING_VIEW, db, action="view findings")

    return await get_version(db, "finding", finding_id, version_id)


@router.post("/{finding_id}/versions/{version_id}/restore", response_model=VersionRestored)
async def restore_finding_version(
    finding_id: str,
    version_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    x_tab_id: Optional[str] = Header(None, max_length=64),
):
    """Restore a finding to a prior version's field values. The current state
    is snapshotted first, so a restore is itself reversible."""
    finding = (await db.execute(select(Finding).where(Finding.id == finding_id))).scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found")

    # Same gates as PATCH: a restore rewrites the finding's content and can
    # move its status, so it must not be a way around either.
    is_admin, is_owner = await _require_finding_edit(finding, current_user, db)

    v = await load_version(db, "finding", finding_id, version_id)

    from utils.versioning import FINDING_VERSIONED_FIELDS
    snap = v.snapshot or {}
    update_data = {f: snap[f] for f in FINDING_VERSIONED_FIELDS if f in snap}
    # Snapshots from before score_model/score_inputs were versioned: if the
    # restore changes the vector, the current calculator inputs describe a
    # different score — drop them (back to the legacy vector-only state)
    # rather than keep a mismatched pair.
    if ("score_model" not in snap and "cvss_vector" in update_data
            and update_data["cvss_vector"] != finding.cvss_vector):
        update_data["score_model"] = None
        update_data["score_inputs"] = None
    # Snapshots store enums as their string value — coerce back before applying.
    if update_data.get("severity") is not None:
        update_data["severity"] = Severity(update_data["severity"])
    if update_data.get("status") is not None:
        statuses = await status_roles.finding_statuses(db)
        if update_data["status"] not in statuses:
            # The snapshot's status has since been deleted: keep the current one.
            del update_data["status"]
        elif update_data["status"] != finding.status:
            await _assert_status_change_allowed(
                db, finding, update_data["status"], is_admin=is_admin, is_owner=is_owner, user_id=current_user.id,
                statuses=statuses,
            )

    # Snapshot the current state first, then apply the restored values.
    from utils.collab_fields import assert_no_other_live_editors
    await assert_no_other_live_editors("finding", finding.id, current_user.id, tab_id=x_tab_id)
    await create_version_snapshot(db, finding, "finding", update_data, current_user.id)
    from utils.peer_review import withdraw_approvals_if_reviewed_changed
    await withdraw_approvals_if_reviewed_changed(
        db, finding.id, [f for f, v in update_data.items() if getattr(finding, f, None) != v])
    restored_status = update_data.pop("status", None)
    for field, value in update_data.items():
        setattr(finding, field, value)
    if restored_status is not None:
        set_finding_status(finding, restored_status, await status_roles.finding_statuses(db))
    finding.updated_by = current_user.id
    await db.commit()

    await create_activity_log(
        db, engagement_id=finding.engagement_id, user_id=current_user.id,
        action="restored_version", resource_type="finding", resource_id=finding.id,
        resource_name=finding.title, details=f"Restored finding to version {v.version}",
    )
    return {"restored_version": v.version}


@router.delete("/{finding_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_finding(
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a finding."""
    result = await db.execute(select(Finding).where(Finding.id == finding_id))
    finding = result.scalar_one_or_none()
    
    if not finding:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding not found"
        )
    
    # Check permissions using RBAC with ANY model
    await require_owned_perm(current_user, finding.engagement_id, finding.created_by,
                             Permission.FINDING_DELETE, Permission.FINDING_DELETE_ANY, db, action="delete this finding")
    
    # Sweep any chain edges this finding participated in (polymorphic,
    # no DB FK — see utils/chain_links.py).
    from utils.chain_links import sweep_chain_links
    await sweep_chain_links(db, "finding", finding.id)
    from utils.thread_cleanup import sweep_threads
    await sweep_threads(db, ["finding", "finding_remediation"], finding.id)
    from utils.versioning import sweep_versions
    await sweep_versions(db, "finding", finding.id)

    # Evidence rows go with the finding (cascade); their objects don't.
    from utils.storage_cleanup import finding_object_keys
    from utils.storage_tx import delete_after_commit
    for key in await finding_object_keys(db, finding.id):
        delete_after_commit(db, key)  # objects go only if the delete commits
    await db.delete(finding)
    await db.commit()

    # Logged once the delete is committed (see create_activity_log).
    await create_activity_log(
        db,
        engagement_id=finding.engagement_id,
        user_id=current_user.id,
        action="deleted_finding",
        resource_type="finding",
        resource_id=finding.id,
        resource_name=finding.title,
        details=f"Deleted finding: {finding.title}"
    )

    return None

@router.post("/{finding_id}/evidence", status_code=status.HTTP_201_CREATED, response_model=EvidenceResponse)
async def upload_evidence(
    finding_id: str,
    file: UploadFile = File(...),
    description: Optional[str] = Form(None, max_length=500),  # evidence.description is String(500)
    include_in_report: bool = Form(True),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Upload an evidence file for a finding."""
    # Check if finding exists
    result = await db.execute(select(Finding).where(Finding.id == finding_id))
    finding = result.scalar_one_or_none()
    
    if not finding:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Finding not found"
        )
    
    # The permission applies to the creator too: a creator bypass let a
    # member downgraded to a role without it keep writing.
    await require_engagement_perm(current_user, finding.engagement_id, Permission.EVIDENCE_CREATE, db,
                                  action="add evidence to this finding")

    statuses = await status_roles.finding_statuses(db)
    if finding.status in statuses.evidence_locked:
        # Chain of custody: what was verified is what the report proves.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Finding is {statuses.label(finding.status)}: evidence is locked. Move it to another status to add evidence.",
        )

    from utils.evidence_upload import store_evidence
    new_evidence = await store_evidence(
        db, file, engagement_id=finding.engagement_id, uploader=current_user,
        description=description, include_in_report=include_in_report, finding_id=finding_id,
    )

    # Log activity
    await create_activity_log(
        db,
        engagement_id=finding.engagement_id,
        user_id=current_user.id,
        action="uploaded_evidence",
        resource_type="evidence",
        resource_id=new_evidence.id,
        resource_name=new_evidence.original_filename,
        details=f"Uploaded evidence for finding: {finding.title}"
    )

    return new_evidence

# ── Cross-Link Endpoints ────────────────────────────────────────────────────

async def _require_finding(finding_id: str, db: AsyncSession, current_user: User) -> "Finding":
    """Load a finding and verify the user has edit permission."""
    result = await db.execute(select(Finding).where(Finding.id == finding_id))
    finding = result.scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")
    # Write gate: the same owner-vs-ANY rule as editing the finding itself —
    # FINDING_EDIT covers your own findings only; anyone else's needs
    # FINDING_EDIT_ANY. (READ_ONLY_ADMIN still needs an explicit grant.)
    await require_owned_perm(current_user, finding.engagement_id, finding.created_by,
                             Permission.FINDING_EDIT, Permission.FINDING_EDIT_ANY, db,
                             action="change this finding's links")
    return finding


# ── Finding ↔ TestCase ──

@router.post("/{finding_id}/testcases/{testcase_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_finding_to_testcase(finding_id: str, testcase_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a finding to a test case."""
    from models.associations import FindingTestCase
    from models.testcase import TestCase as TC
    finding = await _require_finding(finding_id, db, current_user)
    existing = await db.execute(select(FindingTestCase).where(FindingTestCase.finding_id == finding_id, FindingTestCase.testcase_id == testcase_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    tc = (await db.execute(select(TC).where(TC.id == testcase_id))).scalar_one_or_none()
    if not tc:
        raise HTTPException(status_code=404, detail="Test case not found")
    if tc.engagement_id != finding.engagement_id:
        raise HTTPException(status_code=400, detail="Test case belongs to a different engagement")
    db.add(FindingTestCase(finding_id=finding_id, testcase_id=testcase_id))
    await db.commit()
    await log_link_change(db, current_user, finding, "finding", linked=True, other_type="testcase", other_id=testcase_id)


@router.delete("/{finding_id}/testcases/{testcase_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_finding_from_testcase(finding_id: str, testcase_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a finding and a test case."""
    from models.associations import FindingTestCase
    finding = await _require_finding(finding_id, db, current_user)
    result = await db.execute(select(FindingTestCase).where(FindingTestCase.finding_id == finding_id, FindingTestCase.testcase_id == testcase_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, finding, "finding", linked=False, other_type="testcase", other_id=testcase_id)


# ── Finding ↔ VaultItem ──

@router.post("/{finding_id}/vault-items/{vault_item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_finding_to_vault_item(finding_id: str, vault_item_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a finding to a vault item."""
    from models.associations import VaultItemFinding
    from models.vault import VaultItem
    finding = await _require_finding(finding_id, db, current_user)
    existing = await db.execute(select(VaultItemFinding).where(VaultItemFinding.finding_id == finding_id, VaultItemFinding.vault_item_id == vault_item_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    item = (await db.execute(select(VaultItem).where(VaultItem.id == vault_item_id))).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Vault item not found")
    if item.engagement_id != finding.engagement_id:
        raise HTTPException(status_code=400, detail="Vault item belongs to a different engagement")
    db.add(VaultItemFinding(vault_item_id=vault_item_id, finding_id=finding_id))
    await db.commit()
    await log_link_change(db, current_user, finding, "finding", linked=True, other_type="vault_item", other_id=vault_item_id)


@router.delete("/{finding_id}/vault-items/{vault_item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_finding_from_vault_item(finding_id: str, vault_item_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a finding and a vault item."""
    from models.associations import VaultItemFinding
    finding = await _require_finding(finding_id, db, current_user)
    result = await db.execute(select(VaultItemFinding).where(VaultItemFinding.finding_id == finding_id, VaultItemFinding.vault_item_id == vault_item_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, finding, "finding", linked=False, other_type="vault_item", other_id=vault_item_id)


# ── Finding ↔ CleanupArtifact ──

@router.post("/{finding_id}/cleanup-artifacts/{cleanup_artifact_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_finding_to_cleanup_artifact(finding_id: str, cleanup_artifact_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a finding to a cleanup artifact."""
    from models.associations import CleanupArtifactFinding
    from models.cleanup_artifact import CleanupArtifact as CA
    finding = await _require_finding(finding_id, db, current_user)
    existing = await db.execute(select(CleanupArtifactFinding).where(CleanupArtifactFinding.finding_id == finding_id, CleanupArtifactFinding.cleanup_artifact_id == cleanup_artifact_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    ca = (await db.execute(select(CA).where(CA.id == cleanup_artifact_id))).scalar_one_or_none()
    if not ca:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    if ca.engagement_id != finding.engagement_id:
        raise HTTPException(status_code=400, detail="Cleanup artifact belongs to a different engagement")
    db.add(CleanupArtifactFinding(cleanup_artifact_id=cleanup_artifact_id, finding_id=finding_id))
    await db.commit()
    await log_link_change(db, current_user, finding, "finding", linked=True, other_type="cleanup_artifact", other_id=cleanup_artifact_id)


@router.delete("/{finding_id}/cleanup-artifacts/{cleanup_artifact_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_finding_from_cleanup_artifact(finding_id: str, cleanup_artifact_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a finding and a cleanup artifact."""
    from models.associations import CleanupArtifactFinding
    finding = await _require_finding(finding_id, db, current_user)
    result = await db.execute(select(CleanupArtifactFinding).where(CleanupArtifactFinding.finding_id == finding_id, CleanupArtifactFinding.cleanup_artifact_id == cleanup_artifact_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, finding, "finding", linked=False, other_type="cleanup_artifact", other_id=cleanup_artifact_id)


# ── Peer review ──────────────────────────────────────────────────────

from schemas.finding import (
    FindingReviewCreate,
    FindingReviewResponse,
    FindingReviews,
)


async def _load_finding_for_review(finding_id: str, db: AsyncSession, current_user: User, *, write: bool):
    """Load a finding and enforce FINDING_VIEW (any engagement viewer can review).
    `write` uses the write role-bypass pair (no READ_ONLY_ADMIN) for submitting."""
    finding = (await db.execute(select(Finding).where(Finding.id == finding_id))).scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")
    # Writes bypass only for admin / team lead; the gate itself is finding_view.
    bypass = writes_every_engagement(current_user) if write else sees_every_engagement(current_user)
    if bypass:
        return finding
    if not write:
        if not await check_engagement_permission(current_user.id, finding.engagement_id, Permission.FINDING_VIEW.value, db):
            raise permission_denied(Permission.FINDING_VIEW, "view this finding")
        return finding
    # A review counts toward the approval minimum, so submitting one is a
    # write: never for a READ_ONLY user or the read-only admin, and only for
    # an engagement member (the view-all tier reads, it doesn't approve).
    from auth.rbac import _assigned_permissions
    if read_only_blocks(current_user, Permission.FINDING_EDIT) or is_auditor(current_user) or \
            Permission.FINDING_VIEW.value not in await _assigned_permissions(current_user.id, finding.engagement_id, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only a member of this engagement can review its findings; read-only accounts can't.")
    return finding


async def _review_to_response(db: AsyncSession, review) -> FindingReviewResponse:
    reviewer = await db.get(User, review.reviewer_id) if review.reviewer_id else None
    return FindingReviewResponse(
        id=review.id, finding_id=review.finding_id, **user_ref("reviewer", reviewer, review.reviewer_id),
        status=review.status,
        created_at=review.created_at, updated_at=review.updated_at,
    )


@router.get("/{finding_id}/reviews", response_model=FindingReviews)
async def list_finding_reviews(
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reviews on a finding plus the peer-review policy status."""
    from models.finding_review import FindingReview
    from utils.peer_review import get_peer_review_config
    finding = await _load_finding_for_review(finding_id, db, current_user, write=False)

    rows = (await db.execute(
        select(FindingReview, User)
        .outerjoin(User, FindingReview.reviewer_id == User.id)
        .where(FindingReview.finding_id == finding_id)
        .order_by(FindingReview.updated_at.desc())
    )).all()
    reviews = []
    my_review = None
    approvals = 0
    changes_requested = 0
    for rv, reviewer in rows:
        resp = FindingReviewResponse(
            id=rv.id, finding_id=rv.finding_id, **user_ref("reviewer", reviewer, rv.reviewer_id), status=rv.status,
            created_at=rv.created_at, updated_at=rv.updated_at,
        )
        reviews.append(resp)
        if rv.reviewer_id == current_user.id:
            my_review = resp
        # Author's own review (shouldn't exist) never counts toward approvals.
        if rv.reviewer_id != finding.created_by:
            if rv.status == "APPROVED":
                approvals += 1
            elif rv.status == "CHANGES_REQUESTED":
                changes_requested += 1

    required, min_approvals = await get_peer_review_config(db)
    return {
        "reviews": [r.model_dump() for r in reviews],
        "my_review": my_review.model_dump() if my_review else None,
        "approvals": approvals,
        "changes_requested": changes_requested,
        "required": required,
        "min_approvals": min_approvals,
        "satisfied": (not required) or approvals >= min_approvals,
        "author_id": finding.created_by,
        "is_author": finding.created_by == current_user.id,
    }


@router.post("/{finding_id}/reviews", response_model=FindingReviewResponse)
async def submit_finding_review(
    finding_id: str,
    body: FindingReviewCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit or update the current user's peer review of a finding. Authors may
    not review their own finding (two-person rule)."""
    from models.finding_review import FindingReview
    status_val = (body.status or "").strip().upper()
    if status_val not in ("APPROVED", "CHANGES_REQUESTED"):
        raise HTTPException(status_code=400, detail="status must be APPROVED or CHANGES_REQUESTED")

    finding = await _load_finding_for_review(finding_id, db, current_user, write=True)
    if finding.created_by == current_user.id:
        raise HTTPException(status_code=403, detail="You cannot peer-review your own finding.")

    existing = (await db.execute(
        select(FindingReview).where(
            FindingReview.finding_id == finding_id,
            FindingReview.reviewer_id == current_user.id,
        )
    )).scalar_one_or_none()
    if existing:
        existing.status = status_val
        review = existing
    else:
        review = FindingReview(
            finding_id=finding_id, reviewer_id=current_user.id,
            status=status_val,
        )
        db.add(review)
    await db.commit()
    await db.refresh(review)

    await create_activity_log(
        db, engagement_id=finding.engagement_id, user_id=current_user.id,
        action="reviewed_finding", resource_type="finding", resource_id=finding.id,
        resource_name=finding.title,
        details=f"Peer review: {status_val.replace('_', ' ').lower()} on '{finding.title}'",
    )
    return await _review_to_response(db, review)


@router.delete("/{finding_id}/reviews/mine", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_finding_review(
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Withdraw the current user's review of a finding."""
    from models.finding_review import FindingReview
    existing = (await db.execute(
        select(FindingReview).where(
            FindingReview.finding_id == finding_id,
            FindingReview.reviewer_id == current_user.id,
        )
    )).scalar_one_or_none()
    if existing:
        await db.delete(existing)
        await db.commit()
        finding = await db.get(Finding, finding_id)
        if finding is not None:
            await create_activity_log(
                db, engagement_id=finding.engagement_id, user_id=current_user.id,
                action="withdrew_review", resource_type="finding", resource_id=finding.id,
                resource_name=finding.title, details=f"Withdrew peer review on '{finding.title}'",
            )
    return None
