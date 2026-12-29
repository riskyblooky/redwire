from fastapi import APIRouter, Depends, HTTPException, status, Query, Response, UploadFile, File, Form, Header
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.loaders import load, options
from typing import List, Literal, Optional
from datetime import date, datetime, timedelta
from utils import listing
from schemas.page import Page
import logging
from database import get_db
from models.user import User
from models.testcase import TestCase
from schemas.testcase import TestCaseCreate, TestCaseUpdate, TestCaseResponse, TestCaseAssetPorts
from utils.link_visibility import hide_unviewable_links, linked_record_view
from auth.dependencies import get_current_user
from auth.rbac import has_engagement_perm, require_engagement_perm, require_owned_perm, scope_filter
from models.permission import Permission
import uuid
from schemas.evidence import EvidenceResponse
from utils.collaboration import create_activity_log, build_change_summary, compute_changes_dict
from utils.custom_fields import validate_custom_fields
from utils.versioning import create_version_snapshot

logger = logging.getLogger(__name__)

from utils.audit_links import log_link_change

from schemas.version import VersionDetail, VersionRestored, VersionSummary
from utils.versioning import get_version, list_versions, load_version

from schemas.facets import CategoryFacets
from models.detection_result import DetectionResultDef
from utils.record_lifecycle import stamp_testcase_execution

router = APIRouter(prefix="/testcases", tags=["testcases"])


async def _assert_detection_result(db: AsyncSession, key: str) -> None:
    from utils.status_roles import detection_results
    if key not in await detection_results(db):
        raise HTTPException(status_code=400, detail=f"Unknown detection result '{key}'")

# The result filter's values: run and passed / failed / no result recorded,
# or not run yet.
RESULT_FILTERS = ("passed", "failed", "no_result", "not_run")


def _result_clause(values):
    from sqlalchemy import and_, or_
    ran = TestCase.is_executed.is_(True)
    by_value = {
        "passed": and_(ran, TestCase.is_successful.is_(True)),
        "failed": and_(ran, TestCase.is_successful.is_(False)),
        "no_result": and_(ran, TestCase.is_successful.is_(None)),
        "not_run": TestCase.is_executed.is_not(True),
    }
    return or_(*(by_value[v] for v in dict.fromkeys(values)))


def _testcase_list_filters(current_user: User, engagement_id, category, tag, executed, result,
                           created_by, created_after, term, detection=None, client_engs=None,
                           created_before=None, source_runbook=None) -> list:
    """The WHERE clauses of the test-case list (shared with its facets).
    ``engagement_id`` is one id or several; ``result`` one value of
    RESULT_FILTERS or several (any of them); ``client_engs`` is the client
    filter's engagement subquery (utils.list_scope.client_engagements)."""
    from models.associations import TestCaseTag
    from utils.list_scope import as_list
    filters = []
    if engagement_ids := as_list(engagement_id):
        filters.append(TestCase.engagement_id.in_(engagement_ids))
    if client_engs is not None:
        filters.append(TestCase.engagement_id.in_(client_engs))
    if category:
        filters.append(TestCase.category.in_(category))
    if tag:
        filters.append(TestCase.id.in_(select(TestCaseTag.testcase_id).where(TestCaseTag.tag_id.in_(tag))))
    if executed is not None:
        filters.append(TestCase.is_executed.is_(executed))
    if results := as_list(result):
        filters.append(_result_clause(results))
    if detection:
        filters.append(TestCase.detection_result.in_(detection))
    if source_runbook:
        filters.append(TestCase.source_runbook_id.in_(source_runbook))
    if created_by:
        filters.append(TestCase.created_by.in_(
            select(User.id).where(User.username.ilike(listing.contains_pattern(created_by), escape="\\"))))
    if created_after:
        filters.append(TestCase.created_at >= datetime.combine(created_after, datetime.min.time()))
    if created_before:
        # Inclusive: through the end of that day (UTC), as the stats ranges.
        filters.append(TestCase.created_at < datetime.combine(created_before + timedelta(days=1), datetime.min.time()))
    if term:
        filters.append(listing.search_clause(term, [TestCase.title, TestCase.category, TestCase.description]))
    # Restrict to engagements where the caller's role can view these
    # (same rule as the single-item GET) for non-admins
    if (clause := scope_filter(current_user, TestCase.engagement_id, Permission.TESTCASE_VIEW)) is not None:
        filters.append(clause)
    return filters


@router.get("", response_model=Page[TestCaseResponse])
@hide_unviewable_links(TestCaseResponse)
async def get_testcases(
    response: Response,
    engagement_id: Optional[List[str]] = Query(None, description="Engagement ids; any of them."),
    client_id: Optional[List[str]] = Query(None, description="Client ids; any of them (see include_descendants)."),
    include_descendants: bool = Query(True, description="With client_id: also the sub-clients' engagements."),
    category: Optional[List[str]] = Query(None),
    tag: Optional[List[str]] = Query(None, description="Tag ids; any of them."),
    executed: Optional[bool] = Query(None),
    result: Optional[List[Literal["passed", "failed", "no_result", "not_run"]]] = Query(
        None, description="Run and passed / failed / with no result, or not run; any of them."),
    detection: Optional[List[str]] = Query(None, description="Detection result keys; any of them."),
    source_runbook: Optional[List[str]] = Query(None, description="Runbook ids the test cases were applied from; any of them."),
    created_by: Optional[str] = Query(None, max_length=100, description="Creator username contains."),
    created_after: Optional[date] = Query(None, description="Created on or after this day (UTC)."),
    created_before: Optional[date] = Query(None, description="Created on or before this day (UTC)."),
    tree: bool = Query(False, description=(
        "Page over top-level test cases; each page also carries every descendant "
        "of its roots, which X-Total-Count (roots) doesn't count.")),
    page: listing.ListParams = Depends(listing.list_params(default_limit=100)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Test cases matching the filters, paged; the total matching is in
    ``X-Total-Count``. ``q`` searches title, category and description, best
    matches first. Sort by ``created_at`` (default, newest first),
    ``updated_at``, ``title``, ``category``, ``is_executed``, ``result``, ``detection_result``,
    ``unresolved_thread_count``, ``created_by_username`` or
    ``cf:<custom field key>``."""
    # An explicit engagement the caller can't see is refused, not answered
    # with an empty list the UI can't tell from "none yet"; a hidden client
    # is a 404. Both only narrow the caller's scope.
    from utils.list_scope import as_list, check_count, client_engagements, engagement_refs, require_engagements
    engagement_id, client_id = as_list(engagement_id), as_list(client_id)
    check_count("engagement_id", engagement_id)
    check_count("client_id", client_id)
    source_runbook = as_list(source_runbook)
    check_count("source_runbook", source_runbook)
    await require_engagements(current_user, engagement_id, Permission.TESTCASE_VIEW, db, action="view test cases in this engagement")
    client_engs = await client_engagements(current_user, client_id, include_descendants, db)
    from models.discussion import Thread
    from sqlalchemy import func, case, exists
    from sqlalchemy.orm import aliased

    unresolved = func.count(Thread.id).filter(Thread.is_resolved == False)
    # Join with threads to count unresolved threads
    query = select(
        TestCase,
        User.username.label("creator_username"),
        User.full_name.label("creator_full_name"),
        User.profile_photo.label("creator_profile_photo"),
        unresolved.label("unresolved_count")
    ).outerjoin(
        Thread,
        (Thread.resource_type == "testcase") & (Thread.resource_id == TestCase.id)
    ).outerjoin(
        User,
        TestCase.created_by == User.id
    ).group_by(TestCase.id, User.username, User.full_name, User.profile_photo).options(*options("TESTCASE"))

    filters = _testcase_list_filters(current_user, engagement_id, category, tag, executed, result,
                                     created_by, created_after, page.q, detection, client_engs,
                                     created_before, source_runbook)
    if tree:
        # A root: no parent, or one outside this engagement (shown at the top).
        parent = aliased(TestCase)
        filters.append(~exists().where(parent.id == TestCase.parent_id,
                                       parent.engagement_id == TestCase.engagement_id))

    sortable = {
        "created_at": TestCase.created_at,
        "updated_at": TestCase.updated_at,
        "title": func.lower(TestCase.title),
        "category": func.lower(TestCase.category),
        "is_executed": TestCase.is_executed,
        # Not run < failed < run without a result < passed, as in the table.
        "result": case((TestCase.is_executed.is_not(True), 0), (TestCase.is_successful.is_(False), 1),
                       (TestCase.is_successful.is_(True), 3), else_=2),
        "unresolved_thread_count": unresolved,
        "created_by_username": func.lower(User.username),
        # By the configured order, not the key.
        "detection_result": (select(DetectionResultDef.sort_order)
                             .where(DetectionResultDef.key == TestCase.detection_result)
                             .correlate(TestCase).scalar_subquery()),
    }
    if page.sort_by and page.sort_by.startswith("cf:"):
        sortable[page.sort_by] = TestCase.custom_fields[page.sort_by[3:]].as_string()
    rank = listing.search_rank(page.q, [TestCase.title, TestCase.description]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=TestCase.id, rank=rank)
    rows = await listing.count_and_page(db, response, query.where(*filters), page, count_from=TestCase,
                                        filters=filters, order=order)

    if tree and rows:
        # Every descendant of this page's roots (UNION, not UNION ALL: it
        # stops on a parent cycle instead of looping).
        root_ids = [row[0].id for row in rows]
        sub = select(TestCase.id, TestCase.engagement_id).where(TestCase.parent_id.in_(root_ids)).cte(recursive=True)
        child = aliased(TestCase)
        sub = sub.union(select(child.id, child.engagement_id).where(
            child.parent_id == sub.c.id, child.engagement_id == sub.c.engagement_id))
        scope = [f for f in _testcase_list_filters(current_user, engagement_id, None, None, None, None,
                                                   None, None, None)]
        rows = rows + (await db.execute(
            query.where(TestCase.id.in_(select(sub.c.id)), TestCase.id.not_in(root_ids), *scope)
            .order_by(func.lower(TestCase.title), TestCase.id)
        )).all()

    # Batch-load port_ids from TestCaseAsset join table for all test cases
    testcase_ids = [row[0].id for row in rows]
    port_ids_by_testcase: dict[str, dict[str, list[str]]] = {}  # {testcase_id: {asset_id: [port_ids]}}
    if testcase_ids:
        from models.associations import TestCaseAsset
        tca_result = await db.execute(
            select(TestCaseAsset).where(TestCaseAsset.testcase_id.in_(testcase_ids))
        )
        for tca in tca_result.scalars().all():
            pids = tca.parsed_port_ids
            if pids:
                port_ids_by_testcase.setdefault(tca.testcase_id, {})[tca.asset_id] = pids

    refs = await engagement_refs(db, (row[0].engagement_id for row in rows))
    testcases_with_counts = []
    for testcase, creator_username, creator_full_name, creator_profile_photo, unresolved_count in rows:
        testcase_dict = TestCaseResponse.model_validate(testcase).model_dump()
        testcase_dict.update(refs.get(testcase.engagement_id, {}))
        testcase_dict["unresolved_thread_count"] = unresolved_count or 0
        testcase_dict["created_by_username"] = creator_username
        testcase_dict["created_by_full_name"] = creator_full_name
        testcase_dict["created_by_profile_photo"] = creator_profile_photo
        testcase_dict["attack_technique_ids"] = [
            at.technique_id for at in (testcase.attack_techniques or [])
        ]
        # Inject port_ids into each asset
        asset_port_map = port_ids_by_testcase.get(testcase.id, {})
        for asset_dict in testcase_dict.get("assets", []):
            asset_dict["port_ids"] = asset_port_map.get(asset_dict["id"])
        testcases_with_counts.append(TestCaseResponse(**testcase_dict))

    return listing.page(testcases_with_counts, page)

@router.get("/facets", response_model=CategoryFacets)
async def get_testcase_facets(
    engagement_id: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The unfiltered total in scope (for "N of M") and the categories in
    use (filter options) of a paged test-case list."""
    # An explicit engagement the caller can't see is refused, not answered
    # with an empty list the UI can't tell from "none yet".
    if engagement_id:
        await require_engagement_perm(current_user, engagement_id, Permission.TESTCASE_VIEW, db, action="view test cases in this engagement")
    from sqlalchemy import func
    filters = _testcase_list_filters(current_user, engagement_id, None, None, None, None, None, None, None)
    total = (await db.execute(select(func.count()).select_from(TestCase).where(*filters))).scalar_one()
    categories = (await db.execute(
        select(TestCase.category).where(*filters, TestCase.category.is_not(None), TestCase.category != "")
        .distinct().order_by(TestCase.category)
    )).scalars().all()
    return {"total": total, "categories": categories}


@router.get("/{testcase_id}", response_model=TestCaseResponse)
@hide_unviewable_links(TestCaseResponse)
async def get_testcase(
    testcase_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get a specific test case by ID"""
    result = await db.execute(
        select(TestCase, User.username, User.full_name, User.profile_photo)
        .outerjoin(User, TestCase.created_by == User.id)
        .where(TestCase.id == testcase_id)
        .options(*options("TESTCASE"))
    )
    row = result.first()
    
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Test case not found"
        )
    
    testcase, creator_username, creator_full_name, creator_profile_photo = row
    
    # Authorization Check using RBAC
    await require_engagement_perm(current_user, testcase.engagement_id, Permission.TESTCASE_VIEW, db, action="view test cases")
    
    testcase_dict = TestCaseResponse.model_validate(testcase).model_dump()
    testcase_dict["created_by_username"] = creator_username
    testcase_dict["created_by_full_name"] = creator_full_name
    testcase_dict["created_by_profile_photo"] = creator_profile_photo
    testcase_dict["attack_technique_ids"] = [
        at.technique_id for at in (testcase.attack_techniques or [])
    ]

    # Attach port_ids and resolved port details from the join table to each linked asset
    from models.associations import TestCaseAsset
    from models.asset_port import AssetPort
    tc_assets_result = await db.execute(
        select(TestCaseAsset).where(TestCaseAsset.testcase_id == testcase_id)
    )
    tc_assets = tc_assets_result.scalars().all()
    port_ids_map = {}
    all_port_ids = set()
    for tca in tc_assets:
        pids = tca.parsed_port_ids
        if pids:
            port_ids_map[tca.asset_id] = pids
            all_port_ids.update(pids)

    # Fetch actual port objects for resolution
    port_objects_map = {}
    if all_port_ids:
        ports_result = await db.execute(select(AssetPort).where(AssetPort.id.in_(list(all_port_ids))))
        for port in ports_result.scalars().all():
            # Only a port of the asset it's listed under (older rows may hold others).
            if port.id not in (port_ids_map.get(port.asset_id) or ()):
                continue
            port_objects_map[port.id] = {
                "id": port.id,
                "port_number": port.port_number,
                "protocol": port.protocol.value if hasattr(port.protocol, 'value') else str(port.protocol),
                "service_name": port.service_name,
                "state": port.state.value if hasattr(port.state, 'value') else str(port.state),
            }

    for asset_dict in testcase_dict.get("assets", []):
        pids = port_ids_map.get(asset_dict["id"])
        asset_dict["port_ids"] = pids
        if pids:
            asset_dict["linked_ports"] = [port_objects_map[pid] for pid in pids if pid in port_objects_map]

    return TestCaseResponse(**testcase_dict)

@router.post("", response_model=TestCaseResponse, status_code=status.HTTP_201_CREATED)
@hide_unviewable_links(TestCaseResponse)
async def create_testcase(
    testcase_data: TestCaseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new test case"""
    await require_engagement_perm(current_user, testcase_data.engagement_id, Permission.TESTCASE_CREATE, db,
                                  action="create test cases")
    # Validate parent_id if provided
    if testcase_data.parent_id:
        parent_result = await db.execute(select(TestCase).where(TestCase.id == testcase_data.parent_id))
        parent_tc = parent_result.scalar_one_or_none()
        if not parent_tc:
            raise HTTPException(status_code=400, detail="Parent test case not found")
        if parent_tc.engagement_id != testcase_data.engagement_id:
            raise HTTPException(status_code=400, detail="Parent test case must be in the same engagement")

    # Extract tag_ids and attack_technique_ids before creating the model
    tag_ids = testcase_data.tag_ids
    attack_technique_ids = testcase_data.attack_technique_ids
    testcase_dict = testcase_data.model_dump(exclude={"tag_ids", "attack_technique_ids", "template_id"})
    if testcase_dict.get("detection_result") is None:
        testcase_dict.pop("detection_result", None)  # the database default
    else:
        await _assert_detection_result(db, testcase_dict["detection_result"])

    # The template it was made from: only one the caller can see (the
    # picker's own rule, so the id can't probe for drafts).
    if testcase_data.template_id:
        from routers.testcase_templates import _get_visible_template
        from utils.template_revisions import current_revision_number
        try:
            tmpl = await _get_visible_template(testcase_data.template_id, db, current_user)
        except HTTPException:
            raise HTTPException(status_code=400, detail="Test case template not found")
        testcase_dict["source_template_id"] = tmpl.id
        testcase_dict["source_template_revision"] = await current_revision_number(db, "testcase", tmpl.id)

    db_testcase = TestCase(
        id=str(uuid.uuid4()),
        created_by=current_user.id,
        **testcase_dict
    )
    db_testcase.custom_fields = await validate_custom_fields("testcase", testcase_data.custom_fields, db)
    stamp_testcase_execution(db_testcase)

    # Add tags if provided
    if tag_ids:
        from models.finding import Tag
        tag_result = await db.execute(select(Tag).where(Tag.id.in_(tag_ids)))
        db_testcase.tags = tag_result.scalars().all()

    # Add ATT&CK techniques if provided
    if attack_technique_ids:
        from models.associations import TestCaseAttackTechnique
        db_testcase.attack_techniques = [
            TestCaseAttackTechnique(technique_id=tid) for tid in dict.fromkeys(attack_technique_ids)
        ]

    db.add(db_testcase)
    await db.commit()
    # Reload with the response's links (tags also feed the automation context).
    db_testcase = await load(db, TestCase, db_testcase.id)

    # Log activity (self-contained, never raises)
    await create_activity_log(
        db,
        engagement_id=testcase_data.engagement_id,
        user_id=current_user.id,
        action="created_testcase",
        resource_type="testcase",
        resource_id=db_testcase.id,
        resource_name=db_testcase.title,
        details=f"Created test case: {db_testcase.title}",
        extra_context={
            "tags": [t.name.lower() for t in (db_testcase.tags or [])],
            "detection_result": db_testcase.detection_result,
        },
    )

    return db_testcase

@router.put("/{testcase_id}", response_model=TestCaseResponse)
@hide_unviewable_links(TestCaseResponse)
async def update_testcase(
    testcase_id: str,
    testcase_update: TestCaseUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update an existing test case"""
    result = await db.execute(
        select(TestCase).where(TestCase.id == testcase_id)
        # Everything the update replaces (tags, techniques) has to be loaded first.
        .options(*options("TESTCASE"))
    )
    db_testcase = result.scalar_one_or_none()
    
    if not db_testcase:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Test case not found"
        )
    
    # Check permissions using RBAC with ANY model
    await require_owned_perm(current_user, db_testcase.engagement_id, db_testcase.created_by,
                             Permission.TESTCASE_EDIT, Permission.TESTCASE_EDIT_ANY, db, action="modify this test case")
    
    # Update fields
    update_data = testcase_update.model_dump(exclude_unset=True,
                                             exclude={"tag_ids", "attack_technique_ids", "template_id"})

    # A template applied on the edit page re-links the test case to it, as
    # the create form's template_id does (the same visibility rule, so the
    # id can't probe for drafts).
    relinked_template = None
    if testcase_update.template_id:
        from routers.testcase_templates import _get_visible_template
        try:
            relinked_template = await _get_visible_template(testcase_update.template_id, db, current_user)
        except HTTPException:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Test case template not found")

    # GHSA-73v7-5vx4-gfwm: never let the update body re-parent a test case to
    # another engagement (cross-engagement injection / move-by-mass-assign).
    update_data.pop("engagement_id", None)
    if "detection_result" in update_data:
        if update_data["detection_result"] is None:
            del update_data["detection_result"]
        else:
            await _assert_detection_result(db, update_data["detection_result"])

    # Validate/apply custom fields separately (full-replace on save).
    if "custom_fields" in update_data:
        db_testcase.custom_fields = await validate_custom_fields(
            "testcase", update_data.pop("custom_fields"), db
        )

    # Capture change summary before applying updates
    change_details = build_change_summary(db_testcase, update_data, label=f"Updated test case '{db_testcase.title}'")
    # Structured changes for automation matching (GHSA-88hm follow-up).
    changes = compute_changes_dict(db_testcase, update_data)
    if testcase_update.tag_ids is not None:
        change_details += ", tags updated"
    if testcase_update.attack_technique_ids is not None:
        change_details += ", ATT&CK techniques updated"

    # Snapshot current state before applying changes
    await create_version_snapshot(db, db_testcase, "testcase", update_data, current_user.id)

    for field, value in update_data.items():
        setattr(db_testcase, field, value)
    stamp_testcase_execution(db_testcase)

    # Update tags if provided
    if testcase_update.tag_ids is not None:
        from models.finding import Tag
        tag_result = await db.execute(select(Tag).where(Tag.id.in_(testcase_update.tag_ids)))
        db_testcase.tags = tag_result.scalars().all()

    # Update ATT&CK techniques if provided
    if testcase_update.attack_technique_ids is not None:
        from models.associations import TestCaseAttackTechnique
        db_testcase.attack_techniques = [
            TestCaseAttackTechnique(technique_id=tid) for tid in dict.fromkeys(testcase_update.attack_technique_ids)
        ]
    
    db_testcase.updated_by = current_user.id
    if relinked_template is not None:
        from utils.template_revisions import current_revision_number
        db_testcase.source_template_id = relinked_template.id
        db_testcase.source_template_revision = await current_revision_number(db, "testcase", relinked_template.id)
    
    # Validate parent_id if being updated
    if 'parent_id' in update_data:
        new_parent_id = update_data['parent_id']
        if new_parent_id is not None:
            if new_parent_id == testcase_id:
                raise HTTPException(status_code=400, detail="A test case cannot be its own parent")
            parent_result = await db.execute(select(TestCase).where(TestCase.id == new_parent_id))
            parent_tc = parent_result.scalar_one_or_none()
            if not parent_tc:
                raise HTTPException(status_code=400, detail="Parent test case not found")
            if parent_tc.engagement_id != db_testcase.engagement_id:
                raise HTTPException(status_code=400, detail="Parent test case must be in the same engagement")
            # No cycles: the new parent must not be this test case's own
            # descendant (A→B→A loops the tree and the cascade delete).
            seen = {testcase_id}
            ancestor_id = parent_tc.parent_id
            while ancestor_id is not None and ancestor_id not in seen:
                seen.add(ancestor_id)
                ancestor_id = (await db.execute(
                    select(TestCase.parent_id).where(TestCase.id == ancestor_id)
                )).scalar_one_or_none()
            if ancestor_id == testcase_id:
                raise HTTPException(status_code=400, detail="A test case cannot be moved under one of its own sub-cases")
    
    await db.commit()
    db_testcase = await load(db, TestCase, db_testcase.id)  # with the response's links

    # Log activity (self-contained, never raises)
    await create_activity_log(
        db,
        engagement_id=db_testcase.engagement_id,
        user_id=current_user.id,
        action="updated_testcase",
        resource_type="testcase",
        resource_id=db_testcase.id,
        resource_name=db_testcase.title,
        details=change_details,
        extra_context={
            "tags": [t.name.lower() for t in (db_testcase.tags or [])],
            "detection_result": db_testcase.detection_result,
            "changes": changes,
        },
    )

    return db_testcase


# ── Version History ────────────────────────────────────────────────────

@router.get("/{testcase_id}/versions", response_model=list[VersionSummary])
async def get_testcase_versions(
    testcase_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all versions for a test case (most recent first)."""
    result = await db.execute(select(TestCase).where(TestCase.id == testcase_id))
    tc = result.scalar_one_or_none()
    if not tc:
        raise HTTPException(status_code=404, detail="Test case not found")

    await require_engagement_perm(current_user, tc.engagement_id, Permission.TESTCASE_VIEW, db, action="view test cases")

    return await list_versions(db, "testcase", testcase_id)


@router.get("/{testcase_id}/versions/{version_id}", response_model=VersionDetail)
async def get_testcase_version(
    testcase_id: str,
    version_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get the full snapshot of a specific test case version."""
    # Load the parent test case so we have an engagement_id to gate on.
    tc_result = await db.execute(select(TestCase).where(TestCase.id == testcase_id))
    tc = tc_result.scalar_one_or_none()
    if not tc:
        raise HTTPException(status_code=404, detail="Test case not found")

    await require_engagement_perm(current_user, tc.engagement_id, Permission.TESTCASE_VIEW, db, action="view test cases")

    return await get_version(db, "testcase", testcase_id, version_id)


@router.post("/{testcase_id}/versions/{version_id}/restore", response_model=VersionRestored)
async def restore_testcase_version(
    testcase_id: str,
    version_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    x_tab_id: Optional[str] = Header(None, max_length=64),
):
    """Restore a test case to a prior version's field values (snapshotting the
    current state first, so a restore is reversible)."""
    tc = (await db.execute(select(TestCase).where(TestCase.id == testcase_id))).scalar_one_or_none()
    if not tc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test case not found")

    await require_owned_perm(current_user, tc.engagement_id, tc.created_by,
                             Permission.TESTCASE_EDIT, Permission.TESTCASE_EDIT_ANY, db,
                             action="restore a test case version")

    v = await load_version(db, "testcase", testcase_id, version_id)

    from utils.versioning import TESTCASE_VERSIONED_FIELDS
    snap = v.snapshot or {}
    update_data = {f: snap[f] for f in TESTCASE_VERSIONED_FIELDS if f in snap}
    if "detection_result" in update_data:
        # A result deleted since the snapshot: keep the current one.
        from utils.status_roles import detection_results
        if update_data["detection_result"] not in await detection_results(db):
            del update_data["detection_result"]

    from utils.collab_fields import assert_no_other_live_editors
    await assert_no_other_live_editors("testcase", tc.id, current_user.id, tab_id=x_tab_id)
    await create_version_snapshot(db, tc, "testcase", update_data, current_user.id)
    for field, value in update_data.items():
        setattr(tc, field, value)
    stamp_testcase_execution(tc)
    tc.updated_by = current_user.id
    await db.commit()

    await create_activity_log(
        db, engagement_id=tc.engagement_id, user_id=current_user.id,
        action="restored_version", resource_type="testcase", resource_id=tc.id,
        resource_name=tc.title, details=f"Restored test case to version {v.version}",
    )
    return {"restored_version": v.version}


@router.delete("/{testcase_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_testcase(
    testcase_id: str,
    cascade: bool = Query(False, description="If true, also delete all child test cases recursively"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete a test case. If cascade=true, also deletes all descendant test cases."""
    result = await db.execute(select(TestCase).where(TestCase.id == testcase_id))
    db_testcase = result.scalar_one_or_none()
    
    if not db_testcase:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Test case not found"
        )
    
    # Check permissions using RBAC with ANY model
    await require_owned_perm(current_user, db_testcase.engagement_id, db_testcase.created_by,
                             Permission.TESTCASE_DELETE, Permission.TESTCASE_DELETE_ANY, db, action="delete this test case")
    
    # Cascade: collect all descendant IDs and delete them too
    cascade_count = 0
    object_keys: list[str] = []
    if cascade:
        # GHSA-3mpw-xmrg-5rx5: the BFS below must enforce the same own-vs-_ANY
        # gate per descendant that the direct-delete path enforces. Hoist the
        # _ANY lookup once — it is a static property of the (user, engagement)
        # pair within this request.
        # Admin / team lead pass via the role bypass inside the helper.
        has_delete_any = await has_engagement_perm(
            current_user, db_testcase.engagement_id, Permission.TESTCASE_DELETE_ANY, db,
        )

        # BFS to find all descendants
        descendants = []
        queue = [testcase_id]
        visited = {testcase_id}  # guards against a parent cycle already in the data
        while queue:
            parent_id = queue.pop(0)
            children_result = await db.execute(
                select(TestCase).where(TestCase.parent_id == parent_id)
            )
            children = children_result.scalars().all()
            for child in children:
                if child.created_by != current_user.id and not has_delete_any:
                    logger.warning(
                        "Blocked cascade delete by user %s: descendant %s authored by %s",
                        current_user.id, child.id, child.created_by,
                    )
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Cascade delete includes test cases owned by other users; you need the 'testcase_delete_any' permission.",
                    )
                if child.id in visited:
                    continue
                visited.add(child.id)
                descendants.append(child)
                queue.append(child.id)
        # Evidence first: the descendants' flush below would otherwise null
        # their evidence's testcase_id before it can be told apart.
        from utils.storage_cleanup import drop_testcase_evidence
        object_keys = await drop_testcase_evidence(db, [testcase_id] + [d.id for d in descendants])
        # Delete descendants in reverse (leaves first), flushed before the
        # parent: in one flush a parent_id cycle is a CircularDependencyError.
        # Same transaction, so it all still commits (or fails) together.
        for desc in reversed(descendants):
            await db.delete(desc)
        await db.flush()
        cascade_count = len(descendants)

    # Audit details (logged after the commit below). GHSA-3mpw-xmrg-5rx5 follow-up:
    # for cascade deletes, append a JSON payload listing every
    # descendant that got dropped — id, original author, title — so
    # the audit trail shows *whose work* was touched, not just a count.
    # Human readers see the prose prefix; machine consumers (audit
    # dashboards, forensic queries) can parse the JSON at the tail.
    details = f"Deleted test case: {db_testcase.title}"
    if cascade_count > 0:
        details += f" (and {cascade_count} child test case{'s' if cascade_count != 1 else ''})"
        import json as _json
        descendants_payload = [
            {
                "id": d.id,
                "title": d.title,
                "author_id": d.created_by,
            }
            for d in descendants
        ]
        details += " " + _json.dumps({"descendants": descendants_payload})
    # Sweep chain edges for this testcase and every cascade-deleted
    # descendant (polymorphic, no DB FK — see utils/chain_links.py).
    from utils.chain_links import sweep_chain_links
    swept_ids = [db_testcase.id] + [d.id for d in descendants] if cascade else [db_testcase.id]
    await sweep_chain_links(db, "testcase", swept_ids)
    from utils.thread_cleanup import sweep_threads
    await sweep_threads(db, "testcase", swept_ids)
    from utils.versioning import sweep_versions
    await sweep_versions(db, "testcase", swept_ids)
    if not cascade:
        from utils.storage_cleanup import drop_testcase_evidence
        object_keys = await drop_testcase_evidence(db, [db_testcase.id])

    from utils.storage_tx import delete_after_commit
    for key in object_keys:
        delete_after_commit(db, key)  # objects go only if the delete commits
    await db.delete(db_testcase)
    await db.commit()

    # Logged once the parent and descendants are all committed. Logging
    # first committed the descendants' deletes on their own, so a failed
    # parent delete left the tree half-gone (see create_activity_log).
    await create_activity_log(
        db,
        engagement_id=db_testcase.engagement_id,
        user_id=current_user.id,
        action="deleted_testcase",
        resource_type="testcase",
        resource_id=db_testcase.id,
        resource_name=db_testcase.title,
        details=details
    )

    return None

@router.post("/{testcase_id}/findings/{finding_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_finding_to_testcase(
    testcase_id: str,
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Link a finding to a test case"""
    from models.finding import Finding
    from models.associations import FindingTestCase
    
    # Load test case + gate TESTCASE_EDIT (admins bypass).
    testcase = await _require_testcase(testcase_id, db, current_user)

    # Verify finding exists
    f_result = await db.execute(select(Finding).where(Finding.id == finding_id))
    finding = f_result.scalar_one_or_none()
    if not finding:
        raise HTTPException(status_code=404, detail="Finding not found")

    if finding.engagement_id != testcase.engagement_id:
        raise HTTPException(status_code=400, detail="Finding belongs to a different engagement")

    # Check if link already exists
    existing = await db.execute(
        select(FindingTestCase).where(
            FindingTestCase.finding_id == finding_id,
            FindingTestCase.testcase_id == testcase_id
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")

    link = FindingTestCase(finding_id=finding_id, testcase_id=testcase_id)
    db.add(link)
    await db.commit()
    
    await log_link_change(db, current_user, testcase, "testcase", linked=True, other_type="finding", other_id=finding_id)

@router.delete("/{testcase_id}/findings/{finding_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_finding_from_testcase(
    testcase_id: str,
    finding_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Unlink a finding from a test case"""
    from models.associations import FindingTestCase

    # Gate TESTCASE_EDIT (admins bypass); also loads the test case for log context.
    testcase = await _require_testcase(testcase_id, db, current_user)
    
    result = await db.execute(
        select(FindingTestCase).where(
            FindingTestCase.finding_id == finding_id,
            FindingTestCase.testcase_id == testcase_id
        )
    )
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    
    await db.delete(link)
    await db.commit()
    
    await log_link_change(db, current_user, testcase, "testcase", linked=False, other_type="finding", other_id=finding_id)

@router.post("/{testcase_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_asset_to_testcase(
    testcase_id: str,
    asset_id: str,
    body: Optional[TestCaseAssetPorts] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Link an asset to a test case, optionally limited to some of its ports
    (body ``{"port_ids": [...]}``). 409 if already linked; change the ports
    of an existing link with PUT on the same path."""
    from models.asset import Asset
    from models.associations import TestCaseAsset

    # Load test case + gate TESTCASE_EDIT (admins bypass).
    testcase = await _require_testcase(testcase_id, db, current_user)

    # Verify asset exists
    a_result = await db.execute(select(Asset).where(Asset.id == asset_id))
    asset = a_result.scalar_one_or_none()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    if asset.engagement_id != testcase.engagement_id:
        raise HTTPException(status_code=400, detail="Asset belongs to a different engagement")

    # Check if link already exists
    existing = await db.execute(
        select(TestCaseAsset).where(
            TestCaseAsset.testcase_id == testcase_id,
            TestCaseAsset.asset_id == asset_id
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")

    from utils.asset_ports import own_port_ids
    link = TestCaseAsset(testcase_id=testcase_id, asset_id=asset_id,
                         port_ids=await own_port_ids(db, asset_id, body.port_ids if body else None))
    db.add(link)
    await db.commit()

    await log_link_change(db, current_user, testcase, "testcase", linked=True, other_type="asset", other_id=asset_id)


@router.put("/{testcase_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def set_testcase_asset_ports(
    testcase_id: str,
    asset_id: str,
    body: TestCaseAssetPorts,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Set which ports of a linked asset the test case covers
    (``null`` / empty = the whole asset). 404 if the asset isn't linked."""
    from models.associations import TestCaseAsset
    testcase = await _require_testcase(testcase_id, db, current_user)
    link = (await db.execute(
        select(TestCaseAsset).where(TestCaseAsset.testcase_id == testcase_id, TestCaseAsset.asset_id == asset_id)
    )).scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    from utils.asset_ports import own_port_ids
    link.port_ids = await own_port_ids(db, asset_id, body.port_ids)
    await db.commit()
    await create_activity_log(
        db, engagement_id=testcase.engagement_id, user_id=current_user.id,
        action="updated_asset_ports", resource_type="testcase", resource_id=testcase.id,
        resource_name=testcase.title, details=f"Updated the ports covered on asset {asset_id}",
    )


@router.delete("/{testcase_id}/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_asset_from_testcase(
    testcase_id: str,
    asset_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Unlink an asset from a test case"""
    from models.associations import TestCaseAsset

    # Gate TESTCASE_EDIT (admins bypass); also loads the test case for log context.
    testcase = await _require_testcase(testcase_id, db, current_user)

    result = await db.execute(
        select(TestCaseAsset).where(
            TestCaseAsset.testcase_id == testcase_id,
            TestCaseAsset.asset_id == asset_id
        )
    )
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")

    await db.delete(link)
    await db.commit()

    await log_link_change(db, current_user, testcase, "testcase", linked=False, other_type="asset", other_id=asset_id)

@router.post("/{testcase_id}/evidence", status_code=status.HTTP_201_CREATED, response_model=EvidenceResponse)
async def upload_testcase_evidence(
    testcase_id: str,
    file: UploadFile = File(...),
    description: Optional[str] = Form(None, max_length=500),  # evidence.description is String(500)
    include_in_report: bool = Form(True),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Upload an evidence file for a test case."""
    from utils.evidence_upload import store_evidence

    result = await db.execute(select(TestCase).where(TestCase.id == testcase_id))
    testcase = result.scalar_one_or_none()

    if not testcase:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Test case not found"
        )

    # The permission applies to the creator too: a creator bypass let a
    # member downgraded to a role without it keep writing.
    await require_engagement_perm(current_user, testcase.engagement_id, Permission.EVIDENCE_CREATE, db,
                                  action="add evidence to this test case")

    new_evidence = await store_evidence(
        db, file, engagement_id=testcase.engagement_id, uploader=current_user,
        description=description, include_in_report=include_in_report, testcase_id=testcase_id,
    )

    # Log activity
    await create_activity_log(
        db,
        engagement_id=testcase.engagement_id,
        user_id=current_user.id,
        action="uploaded_evidence",
        resource_type="testcase",
        resource_id=testcase.id,
        resource_name=testcase.title,
        details=f"Uploaded evidence '{file.filename}' to test case '{testcase.title}'"
    )

    return new_evidence


# ── Cross-Link: TestCase ↔ VaultItem / CleanupArtifact ───────────────────────

async def _require_testcase(testcase_id: str, db: AsyncSession, current_user: User) -> TestCase:
    """Load a test case and verify the user has edit permission."""
    result = await db.execute(select(TestCase).where(TestCase.id == testcase_id))
    tc = result.scalar_one_or_none()
    if not tc:
        raise HTTPException(status_code=404, detail="Test case not found")
    # Write gate: READ_ONLY_ADMIN views everything but only writes with an explicit grant.
    # The owner rule, as for editing the test case itself: its links are
    # part of the record.
    await require_owned_perm(current_user, tc.engagement_id, tc.created_by,
                             Permission.TESTCASE_EDIT, Permission.TESTCASE_EDIT_ANY, db, action="modify this test case")
    return tc


@router.post("/{testcase_id}/vault-items/{vault_item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_testcase_to_vault_item(testcase_id: str, vault_item_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a test case to a vault item."""
    from models.associations import VaultItemTestCase
    from models.vault import VaultItem
    tc = await _require_testcase(testcase_id, db, current_user)
    existing = await db.execute(select(VaultItemTestCase).where(VaultItemTestCase.testcase_id == testcase_id, VaultItemTestCase.vault_item_id == vault_item_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    item = (await db.execute(select(VaultItem).where(VaultItem.id == vault_item_id))).scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Vault item not found")
    if item.engagement_id != tc.engagement_id:
        raise HTTPException(status_code=400, detail="Vault item belongs to a different engagement")
    db.add(VaultItemTestCase(vault_item_id=vault_item_id, testcase_id=testcase_id))
    await db.commit()
    await log_link_change(db, current_user, tc, "testcase", linked=True, other_type="vault_item", other_id=vault_item_id)


@router.delete("/{testcase_id}/vault-items/{vault_item_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_testcase_from_vault_item(testcase_id: str, vault_item_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a test case and a vault item."""
    from models.associations import VaultItemTestCase
    testcase = await _require_testcase(testcase_id, db, current_user)
    result = await db.execute(select(VaultItemTestCase).where(VaultItemTestCase.testcase_id == testcase_id, VaultItemTestCase.vault_item_id == vault_item_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, testcase, "testcase", linked=False, other_type="vault_item", other_id=vault_item_id)


@router.post("/{testcase_id}/cleanup-artifacts/{cleanup_artifact_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def link_testcase_to_cleanup_artifact(testcase_id: str, cleanup_artifact_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Link a test case to a cleanup artifact."""
    from models.associations import CleanupArtifactTestCase
    from models.cleanup_artifact import CleanupArtifact as CA
    tc = await _require_testcase(testcase_id, db, current_user)
    existing = await db.execute(select(CleanupArtifactTestCase).where(CleanupArtifactTestCase.testcase_id == testcase_id, CleanupArtifactTestCase.cleanup_artifact_id == cleanup_artifact_id))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Already linked")
    ca = (await db.execute(select(CA).where(CA.id == cleanup_artifact_id))).scalar_one_or_none()
    if not ca:
        raise HTTPException(status_code=404, detail="Cleanup artifact not found")
    if ca.engagement_id != tc.engagement_id:
        raise HTTPException(status_code=400, detail="Cleanup artifact belongs to a different engagement")
    db.add(CleanupArtifactTestCase(cleanup_artifact_id=cleanup_artifact_id, testcase_id=testcase_id))
    await db.commit()
    await log_link_change(db, current_user, tc, "testcase", linked=True, other_type="cleanup_artifact", other_id=cleanup_artifact_id)


@router.delete("/{testcase_id}/cleanup-artifacts/{cleanup_artifact_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(linked_record_view)])
async def unlink_testcase_from_cleanup_artifact(testcase_id: str, cleanup_artifact_id: str, db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove the link between a test case and a cleanup artifact."""
    from models.associations import CleanupArtifactTestCase
    testcase = await _require_testcase(testcase_id, db, current_user)
    result = await db.execute(select(CleanupArtifactTestCase).where(CleanupArtifactTestCase.testcase_id == testcase_id, CleanupArtifactTestCase.cleanup_artifact_id == cleanup_artifact_id))
    link = result.scalar_one_or_none()
    if not link:
        raise HTTPException(status_code=404, detail="Link not found")
    await db.delete(link)
    await db.commit()
    await log_link_change(db, current_user, testcase, "testcase", linked=False, other_type="cleanup_artifact", other_id=cleanup_artifact_id)
