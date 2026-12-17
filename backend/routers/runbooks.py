from fastapi import APIRouter, Depends, HTTPException, status, Query, Response
from auth.rbac import permission_denied
from utils import listing
from schemas.page import Page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, text
from sqlalchemy.orm import selectinload
from typing import Optional
from datetime import datetime
import logging
from database import get_db
from utils import template_revisions
import uuid

from models.user import User
from models.permission import Permission
from auth.permissions import (
    has_global_permission, has_global_permission_or_auditor, require_global_permission,
)
from models.template_status import TemplateStatus
from models.runbook import Runbook, RunbookItem
from models.testcase_template import TestCaseTemplate
from models.testcase import TestCase
from schemas.runbook import RunbookCreate, RunbookUpdate, RunbookResponse
from schemas.template_workflow import TemplateRejectRequest, TemplateApproveRequest
from utils.template_workflow import (
    enforce_approve_workflow, notify_author, notify_curators, review_required, visible_statuses_clause,
)
from auth.dependencies import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/runbooks", tags=["runbooks"])


# Curating the shared runbook library (approve / publish / edit-published /
# unpublish / archive) is the global RUNBOOK_EDIT permission, delegable via a
# group grant (ADMIN holds it; READ_ONLY_ADMIN does not). Deleting a
# published runbook is gated separately on RUNBOOK_DELETE. SUBMITTED items
# are read by the curators plus the auditor (has_global_permission_or_auditor).


def _enforce_referenced_templates_published(
    runbook: Runbook, current_user: User, gate: str, only_items: set[str] | None = None
) -> None:
    """GHSA-8357-pmf3-28f8: refuse approve/apply if any referenced
    testcase-template isn't PUBLISHED. Items with a missing template row
    are tolerated (apply skips them; approve doesn't materialize anything
    from them) so an orphaned reference doesn't block the workflow.

    Without this gate, a creator's never-reviewed DRAFT template would
    materialize into every engagement that applies the runbook (apply
    derefs ``item.template`` live), and a later unpublish-edit cycle on
    a previously-PUBLISHED template would push the new body into every
    apply that follows. Items frozen at approval (``_freeze_items``) don't
    read the live template on apply, so they're exempt on the apply gate.
    """
    offenders = []
    for item in runbook.items or []:
        if only_items is not None and item.id not in only_items:
            continue  # a subset apply only materializes the chosen items
        tmpl = item.template
        if tmpl is None:
            continue
        if gate == "apply" and _uses_frozen(runbook, item):
            continue
        # An archived template was reviewed before it was retired: a runbook
        # still using it applies, but can't be (re)approved with it.
        if tmpl.status != TemplateStatus.PUBLISHED and not (gate == "apply" and tmpl.status == TemplateStatus.ARCHIVED):
            offenders.append(f"{tmpl.title!r} ({tmpl.status.value})")
    if offenders:
        logger.warning(
            "Blocked runbook %s on %s by user %s: %d non-PUBLISHED template(s): %s",
            gate, runbook.id, current_user.id, len(offenders), ", ".join(offenders[:5]),
        )
        plural = len(offenders) != 1
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Runbook references {len(offenders)} testcase-template"
                f"{'s' if plural else ''} that {'are' if plural else 'is'} "
                "not PUBLISHED. Every referenced template must be PUBLISHED "
                "before the runbook can be approved or applied."
            ),
        )


def _freeze_items(runbook: Runbook) -> None:
    """Snapshot each item's template content onto the item (approve time)."""
    now = datetime.utcnow()
    for item in runbook.items or []:
        tmpl = item.template
        if tmpl is None:
            continue
        item.frozen_title = tmpl.title
        item.frozen_category = tmpl.category
        item.frozen_description = tmpl.description
        item.frozen_steps = tmpl.steps
        item.frozen_expected_result = tmpl.expected_result
        item.frozen_at = now


def _uses_frozen(runbook: Runbook, item: RunbookItem) -> bool:
    return runbook.status == TemplateStatus.PUBLISHED and item.frozen_at is not None


async def _visibility_clause(current_user: User, db: AsyncSession, status_filter=None):
    """SQL clause matching runbooks the user is allowed to see (archived
    ones only when asked for by status)."""
    return visible_statuses_clause(Runbook, current_user.id, await has_global_permission_or_auditor(current_user, Permission.RUNBOOK_EDIT, db), status_filter)


async def _load_runbook(runbook_id: str, db: AsyncSession) -> Runbook | None:
    result = await db.execute(
        select(Runbook)
        .where(Runbook.id == runbook_id)
        .options(selectinload(Runbook.items).selectinload(RunbookItem.template))
    )
    return result.scalar_one_or_none()


async def _is_visible(runbook: Runbook, current_user: User, db: AsyncSession) -> bool:
    if runbook.status in (TemplateStatus.PUBLISHED, TemplateStatus.ARCHIVED):
        return True
    if runbook.created_by == current_user.id:
        return True
    if runbook.status == TemplateStatus.SUBMITTED and await has_global_permission_or_auditor(current_user, Permission.RUNBOOK_EDIT, db):
        return True
    return False


async def _ensure_template_visible(
    template_id: str | None, current_user: User, db: AsyncSession
) -> None:
    """GHSA-r9qx-3j9h-qx7f: refuse to link a runbook item to a template the
    caller can't see. Mirrors testcase_templates.py's read-time gate:
    PUBLISHED to all, otherwise creator-only (manage roles see all)."""
    if not template_id:
        return
    template = (
        await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    ).scalar_one_or_none()
    if template is None:
        raise HTTPException(status_code=404, detail="Referenced template not found")
    if template.status == TemplateStatus.PUBLISHED:
        return
    if template.created_by == current_user.id:
        return
    if await has_global_permission(current_user, Permission.RUNBOOK_EDIT, db):
        return
    raise HTTPException(
        status_code=403,
        detail="You do not have access to one of the referenced templates.",
    )


@router.get("", response_model=Page[RunbookResponse])
async def get_runbooks(
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    runbook_type: Optional[str] = Query(None),
    status_filter: Optional[TemplateStatus] = Query(None, alias="status"),
    mine: bool = Query(False, description="Only the caller's own"),
    unused: bool = Query(False, description="Only runbooks never applied"),
    stale: bool = Query(False, description="Only runbooks not updated in the last 12 months"),
    page: listing.ListParams = Depends(listing.list_params(default_limit=100)),
):
    """List runbooks visible to the user (PUBLISHED to all; DRAFT/SUBMITTED scoped per workflow rules)."""
    base = select(Runbook).where(await _visibility_clause(current_user, db, status_filter))
    if runbook_type:
        base = base.where(Runbook.runbook_type == runbook_type)
    if status_filter:
        base = base.where(Runbook.status == status_filter)
    if mine:
        base = base.where(Runbook.created_by == current_user.id)
    if unused or stale:
        base = base.where(*template_revisions.library_filters(Runbook, TestCase.source_runbook_id, unused, stale))
    if page.q:
        base = base.where(listing.search_clause(page.q, [Runbook.name, Runbook.runbook_type, Runbook.description]))

    # Total (pre-pagination) for the paging controls, in X-Total-Count.
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    listing.set_total(response, total, page)

    sort_map = {
        "name": Runbook.name,
        "status": Runbook.status,
        "runbook_type": Runbook.runbook_type,
        "updated_at": Runbook.updated_at,
        "usage_count": Runbook.usage_count,
    }
    # Sorts by name are case-insensitive; a search ranks whole matches first.
    sort_map["name"] = func.lower(Runbook.name)
    rank = listing.search_rank(page.q, [Runbook.name]) if page.q else None
    order = listing.order_keys(page, sort_map, default="name", default_descending=False, pk=Runbook.id, rank=rank)

    result = await db.execute(
        base.options(selectinload(Runbook.items).selectinload(RunbookItem.template))
            .order_by(*order).offset(page.skip).limit(page.limit)
    )
    return listing.page(result.scalars().all(), page)


@router.get("/{runbook_id}", response_model=RunbookResponse)
async def get_runbook(
    runbook_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a specific runbook with its items."""
    runbook = await _load_runbook(runbook_id, db)
    if not runbook or not await _is_visible(runbook, current_user, db):
        raise HTTPException(status_code=404, detail="Runbook not found")
    return runbook


@router.post("", response_model=RunbookResponse, status_code=status.HTTP_201_CREATED)
async def create_runbook(
    data: RunbookCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new runbook. Any authenticated user — starts as DRAFT."""
    runbook = Runbook(
        id=str(uuid.uuid4()),
        name=data.name,
        description=data.description,
        runbook_type=data.runbook_type,
        status=TemplateStatus.DRAFT,
        created_by=current_user.id,
    )
    db.add(runbook)
    await db.flush()

    temp_to_id = {}
    for item_data in data.items:
        item_id = str(uuid.uuid4())
        temp_to_id[item_data.temp_key] = item_id

        parent_id = None
        if item_data.parent_temp_key:
            parent_id = temp_to_id.get(item_data.parent_temp_key)
            if not parent_id:
                raise HTTPException(status_code=400, detail=f"Invalid parent_temp_key: {item_data.parent_temp_key}")

        await _ensure_template_visible(item_data.template_id, current_user, db)
        item = RunbookItem(
            id=item_id,
            runbook_id=runbook.id,
            template_id=item_data.template_id,
            parent_id=parent_id,
            sort_order=item_data.sort_order,
        )
        db.add(item)

    await db.commit()

    return await _load_runbook(runbook.id, db)


@router.put("/{runbook_id}", response_model=RunbookResponse)
async def update_runbook(
    runbook_id: str,
    data: RunbookUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a runbook.

    - DRAFT: editable by creator (or manage roles).
    - SUBMITTED: locked. Withdraw or reject before editing.
    - PUBLISHED: editable only by manage roles.
    """
    result = await db.execute(
        select(Runbook).where(Runbook.id == runbook_id).options(selectinload(Runbook.items))
    )
    runbook = result.scalar_one_or_none()
    if not runbook:
        raise HTTPException(status_code=404, detail="Runbook not found")

    if runbook.status == TemplateStatus.SUBMITTED:
        raise HTTPException(
            status_code=409,
            detail="Submitted runbooks are locked. Withdraw or reject the submission to edit.",
        )
    if runbook.status == TemplateStatus.ARCHIVED:
        raise HTTPException(status_code=409, detail="Archived runbooks are read-only. Unarchive it to edit.")

    if runbook.status == TemplateStatus.DRAFT:
        if runbook.created_by != current_user.id and not await has_global_permission(current_user, Permission.RUNBOOK_EDIT, db):
            raise HTTPException(status_code=403, detail="Only the creator can edit a draft")
    else:  # PUBLISHED
        await require_global_permission(Permission.RUNBOOK_EDIT, current_user, db, "edit a published runbook")

    from utils.partial_update import sent_fields
    sent = sent_fields(data, required=('name', 'items'))
    if "name" in sent:
        runbook.name = data.name
    if "description" in sent:
        runbook.description = data.description
    if "runbook_type" in sent:  # null clears the type
        runbook.runbook_type = data.runbook_type
    runbook.updated_by = current_user.id

    if "items" in sent:
        for old_item in runbook.items:
            await db.delete(old_item)
        await db.flush()

        temp_to_id = {}
        for item_data in data.items:
            item_id = str(uuid.uuid4())
            temp_to_id[item_data.temp_key] = item_id

            parent_id = None
            if item_data.parent_temp_key:
                parent_id = temp_to_id.get(item_data.parent_temp_key)
                if not parent_id:
                    raise HTTPException(status_code=400, detail=f"Invalid parent_temp_key: {item_data.parent_temp_key}")

            await _ensure_template_visible(item_data.template_id, current_user, db)
            item = RunbookItem(
                id=item_id,
                runbook_id=runbook.id,
                template_id=item_data.template_id,
                parent_id=parent_id,
                sort_order=item_data.sort_order,
            )
            db.add(item)

        if runbook.status == TemplateStatus.PUBLISHED:
            # A manager editing a published runbook's items is re-approving
            # them: same published-template gate as approve, then refreeze.
            await db.flush()
            runbook = (await db.execute(
                select(Runbook).where(Runbook.id == runbook.id)
                .options(selectinload(Runbook.items).selectinload(RunbookItem.template))
                .execution_options(populate_existing=True)
            )).scalar_one()
            _enforce_referenced_templates_published(runbook, current_user, "approve")
            _freeze_items(runbook)

    if runbook.status == TemplateStatus.PUBLISHED:
        # A published runbook's edit is a new revision (when the content changed).
        await template_revisions.record_revision(db, "runbook", runbook, current_user.id, "edited")
    await db.commit()

    return await _load_runbook(runbook.id, db)


@router.delete("/{runbook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_runbook(
    runbook_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a runbook. SUBMITTED is blocked."""
    result = await db.execute(select(Runbook).where(Runbook.id == runbook_id))
    runbook = result.scalar_one_or_none()
    if not runbook:
        raise HTTPException(status_code=404, detail="Runbook not found")

    if runbook.status == TemplateStatus.SUBMITTED:
        raise HTTPException(
            status_code=409,
            detail="Submitted runbooks cannot be deleted. Withdraw or reject the submission first.",
        )

    # The creator may delete their own draft; anything else (someone else's
    # draft, a published runbook) takes runbook_delete — a permission, not
    # the ADMIN role name.
    own_draft = runbook.status == TemplateStatus.DRAFT and runbook.created_by == current_user.id
    if not own_draft and not await has_global_permission(current_user, Permission.RUNBOOK_DELETE, db):
        raise HTTPException(
            status_code=403,
            detail="Only the creator can delete a draft" if runbook.status == TemplateStatus.DRAFT
            else permission_denied(Permission.RUNBOOK_DELETE, "delete a published runbook").detail,
        )

    await template_revisions.delete_revisions(db, "runbook", runbook.id)
    await db.delete(runbook)
    await db.commit()
    return None


# ── Workflow transitions ──────────────────────────────────────────────────

@router.post("/{runbook_id}/submit", response_model=RunbookResponse)
async def submit_runbook(
    runbook_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit a draft for review (DRAFT → SUBMITTED), or publish it directly
    when runbooks don't require review. Creator only."""
    result = await db.execute(select(Runbook).where(Runbook.id == runbook_id))
    runbook = result.scalar_one_or_none()
    if not runbook:
        raise HTTPException(status_code=404, detail="Runbook not found")
    if runbook.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Only the creator can submit a draft")
    if runbook.status != TemplateStatus.DRAFT:
        raise HTTPException(status_code=409, detail=f"Cannot submit a runbook in {runbook.status.value} state")

    runbook.review_note = None
    runbook.updated_by = current_user.id
    if not await review_required(db, "runbook"):
        # Review is off for runbooks: the author's submit publishes, behind
        # the same published-template gate and freeze as approve.
        runbook = await _load_runbook(runbook.id, db)
        _enforce_referenced_templates_published(runbook, current_user, "approve")
        _freeze_items(runbook)
        runbook.status = TemplateStatus.PUBLISHED
        runbook.published_at = datetime.utcnow()
        runbook.published_by = current_user.id
        await template_revisions.record_revision(db, "runbook", runbook, current_user.id, "published")
        await db.commit()
        return await _load_runbook(runbook.id, db)

    runbook.status = TemplateStatus.SUBMITTED
    runbook.submitted_at = datetime.utcnow()
    await db.commit()
    await notify_curators(db, "runbook", Permission.RUNBOOK_EDIT, runbook, current_user.id)
    await db.commit()
    return await _load_runbook(runbook.id, db)


@router.post("/{runbook_id}/withdraw", response_model=RunbookResponse)
async def withdraw_runbook(
    runbook_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Withdraw a submission back to draft (SUBMITTED → DRAFT). Creator only."""
    result = await db.execute(select(Runbook).where(Runbook.id == runbook_id))
    runbook = result.scalar_one_or_none()
    if not runbook:
        raise HTTPException(status_code=404, detail="Runbook not found")
    if runbook.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Only the creator can withdraw a submission")
    if runbook.status != TemplateStatus.SUBMITTED:
        raise HTTPException(status_code=409, detail=f"Cannot withdraw a runbook in {runbook.status.value} state")

    runbook.status = TemplateStatus.DRAFT
    runbook.submitted_at = None
    runbook.updated_by = current_user.id

    await db.commit()
    return await _load_runbook(runbook.id, db)


@router.post("/{runbook_id}/approve", response_model=RunbookResponse)
async def approve_runbook(
    runbook_id: str,
    payload: Optional[TemplateApproveRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Approve and publish (DRAFT or SUBMITTED → PUBLISHED). Manage roles only."""
    await require_global_permission(Permission.RUNBOOK_EDIT, current_user, db, "publish runbooks")

    runbook = await _load_runbook(runbook_id, db)
    if not runbook:
        raise HTTPException(status_code=404, detail="Runbook not found")
    enforce_approve_workflow(runbook, current_user, payload, "runbook")
    if runbook.status not in (TemplateStatus.DRAFT, TemplateStatus.SUBMITTED):
        raise HTTPException(status_code=409, detail=f"Cannot publish a runbook in {runbook.status.value} state")

    # GHSA-8357-pmf3-28f8: every referenced template must be PUBLISHED.
    _enforce_referenced_templates_published(runbook, current_user, "approve")
    _freeze_items(runbook)

    was_submitted = runbook.status == TemplateStatus.SUBMITTED
    runbook.status = TemplateStatus.PUBLISHED
    runbook.published_at = datetime.utcnow()
    runbook.published_by = current_user.id
    runbook.review_note = None
    runbook.updated_by = current_user.id
    await template_revisions.record_revision(db, "runbook", runbook, current_user.id, "published")

    await db.commit()
    if was_submitted:
        await notify_author(db, "runbook", runbook, current_user.id, approved=True)
        await db.commit()
    return await _load_runbook(runbook.id, db)


@router.post("/{runbook_id}/reject", response_model=RunbookResponse)
async def reject_runbook(
    runbook_id: str,
    payload: TemplateRejectRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reject a submission with feedback (SUBMITTED → DRAFT). Manage roles only."""
    await require_global_permission(Permission.RUNBOOK_EDIT, current_user, db, "reject runbook submissions")

    result = await db.execute(select(Runbook).where(Runbook.id == runbook_id))
    runbook = result.scalar_one_or_none()
    if not runbook:
        raise HTTPException(status_code=404, detail="Runbook not found")
    if runbook.status != TemplateStatus.SUBMITTED:
        raise HTTPException(status_code=409, detail="Only submitted runbooks can be rejected")

    runbook.status = TemplateStatus.DRAFT
    runbook.submitted_at = None
    runbook.review_note = payload.review_note
    runbook.updated_by = current_user.id

    await db.commit()
    await notify_author(db, "runbook", runbook, current_user.id, approved=False, note=payload.review_note)
    await db.commit()
    return await _load_runbook(runbook.id, db)


@router.post("/{runbook_id}/unpublish", response_model=RunbookResponse)
async def unpublish_runbook(
    runbook_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Move a published runbook back to draft (PUBLISHED → DRAFT). Manage roles only."""
    await require_global_permission(Permission.RUNBOOK_EDIT, current_user, db, "unpublish runbooks")

    result = await db.execute(select(Runbook).where(Runbook.id == runbook_id))
    runbook = result.scalar_one_or_none()
    if not runbook:
        raise HTTPException(status_code=404, detail="Runbook not found")
    if runbook.status != TemplateStatus.PUBLISHED:
        raise HTTPException(status_code=409, detail="Only published runbooks can be unpublished")

    # Same rule as templates: another user's (or a seeded) runbook goes back
    # to the review queue, since a DRAFT is visible only to its creator and
    # would be stranded where no manager could see it.
    if runbook.created_by == current_user.id:
        runbook.status = TemplateStatus.DRAFT
        runbook.submitted_at = None
    else:
        runbook.status = TemplateStatus.SUBMITTED
        runbook.submitted_at = datetime.utcnow()
    runbook.published_at = None
    runbook.published_by = None
    runbook.updated_by = current_user.id

    await db.commit()
    return await _load_runbook(runbook.id, db)


from schemas.runbook import (
    RunbookApply,
)


async def _set_archived(runbook_id: str, archived: bool, db: AsyncSession, current_user: User):
    await require_global_permission(Permission.RUNBOOK_EDIT, current_user, db, "archive or unarchive runbooks")
    runbook = (await db.execute(select(Runbook).where(Runbook.id == runbook_id))).scalar_one_or_none()
    if not runbook:
        raise HTTPException(status_code=404, detail="Runbook not found")
    want_from = TemplateStatus.PUBLISHED if archived else TemplateStatus.ARCHIVED
    if runbook.status != want_from:
        raise HTTPException(status_code=409, detail=(
            "Only published runbooks can be archived" if archived else "Only archived runbooks can be unarchived"))
    runbook.status = TemplateStatus.ARCHIVED if archived else TemplateStatus.PUBLISHED
    runbook.updated_by = current_user.id
    await db.commit()
    return await _load_runbook(runbook.id, db)


@router.post("/{runbook_id}/archive", response_model=RunbookResponse)
async def archive_runbook(
    runbook_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retire a published runbook (PUBLISHED → ARCHIVED): hidden from the
    runbook picker and default lists, and no longer applied."""
    return await _set_archived(runbook_id, True, db, current_user)


@router.post("/{runbook_id}/unarchive", response_model=RunbookResponse)
async def unarchive_runbook(
    runbook_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Bring an archived runbook back (ARCHIVED → PUBLISHED)."""
    return await _set_archived(runbook_id, False, db, current_user)


@router.post("/{runbook_id}/apply/{engagement_id}", status_code=status.HTTP_204_NO_CONTENT)
async def apply_runbook_to_engagement(
    runbook_id: str,
    engagement_id: str,
    body: Optional[RunbookApply] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Apply a runbook to an engagement — creates real TestCase records
    from the runbook's template tree. Optionally nest under an existing
    test case via the body's parent_testcase_id, and apply only some items
    via item_ids: an item left out is skipped and its chosen descendants
    attach to the nearest chosen ancestor (or the parent test case / top
    level). Each test case records the runbook and item it came from.

    The runbook must be visible to the user (PUBLISHED, or their own DRAFT/SUBMITTED).
    """
    parent_testcase_id = body.parent_testcase_id if body else None
    item_ids = body.item_ids if body else None
    from auth.rbac import require_engagement_perm
    from models.permission import Permission
    from utils.collaboration import create_activity_log

    runbook = await _load_runbook(runbook_id, db)
    if not runbook or not await _is_visible(runbook, current_user, db):
        raise HTTPException(status_code=404, detail="Runbook not found")
    if runbook.status == TemplateStatus.ARCHIVED:
        raise HTTPException(status_code=409, detail="This runbook is archived. Unarchive it to apply it.")

    # GHSA-8357-pmf3-28f8: refuse the materialization if any referenced
    # template has drifted off PUBLISHED since approval (or was never
    # PUBLISHED in the first place — apply doesn't require approve).
    chosen: set[str] | None = None
    if item_ids is not None:
        chosen = set(item_ids)
        if not chosen:
            raise HTTPException(status_code=400, detail="Pick at least one runbook item to apply.")
        if unknown := chosen - {item.id for item in runbook.items}:
            raise HTTPException(status_code=400, detail=f"{len(unknown)} of the chosen items are not in this runbook.")
    _enforce_referenced_templates_published(runbook, current_user, "apply", chosen)

    # Check engagement-scoped testcase create permission
    await require_engagement_perm(current_user, engagement_id, Permission.TESTCASE_CREATE, db, action="create test cases")

    # If nesting under an existing test case, verify it belongs to the
    # target engagement. Otherwise an attacker could parent the new test
    # cases under a foreign engagement's testcase tree.
    if parent_testcase_id:
        parent_tc = (await db.execute(
            select(TestCase).where(TestCase.id == parent_testcase_id)
        )).scalar_one_or_none()
        if not parent_tc:
            raise HTTPException(status_code=404, detail="Parent test case not found")
        if parent_tc.engagement_id != engagement_id:
            raise HTTPException(status_code=400, detail="Parent test case belongs to a different engagement")

    # Template variables ({{ engagement.name }} …) in the items' text are
    # filled in with this engagement's values (utils/template_variables: a
    # whitelist token replace, never evaluated). Unknown ones stay as written.
    from utils import template_variables as template_vars
    var_values = await template_vars.build_values(db, current_user, engagement_id)
    unresolved_vars: list[str] = []

    # Build test cases from runbook items, preserving tree structure
    runbook_item_id_to_testcase_id = {}
    created_testcases = []
    used_template_ids = []   # one entry per materialized test case (for usage counters)

    items_by_parent = {}
    for item in runbook.items:
        key = item.parent_id or "__root__"
        items_by_parent.setdefault(key, []).append(item)

    for key in items_by_parent:
        items_by_parent[key].sort(key=lambda x: x.sort_order)

    queue = list(items_by_parent.get("__root__", []))
    ordered_items = []
    while queue:
        current = queue.pop(0)
        ordered_items.append(current)
        children = items_by_parent.get(current.id, [])
        queue.extend(children)

    # Each test case records its template's revision (the one current when
    # the item was frozen, for a frozen copy): looked up for all at once.
    revision_at = await template_revisions.revision_numbers(db, "testcase", [
        (item.template_id, item.frozen_at if _uses_frozen(runbook, item) else None)
        for item in ordered_items if item.template is not None])

    for item in ordered_items:
        template = item.template
        frozen = _uses_frozen(runbook, item)
        # Parent: the test case made from the parent item (or, for a
        # skipped parent, whatever it nested under), else the requested
        # parent test case — a top-level item never lands at the root when
        # parent_testcase_id was given.
        tc_parent_id = (runbook_item_id_to_testcase_id.get(item.parent_id) if item.parent_id else None) \
            or parent_testcase_id
        # Not chosen (subset apply) or no template left: skipped, and its
        # children nest under whatever it would have nested under.
        if (chosen is not None and item.id not in chosen) or (not template and not frozen):
            runbook_item_id_to_testcase_id[item.id] = tc_parent_id
            continue

        texts, unknown_vars, unavailable_vars = template_vars.resolve_fields({
            "title": item.frozen_title if frozen else template.title,
            "description": item.frozen_description if frozen else template.description,
            "steps": item.frozen_steps if frozen else template.steps,
            "expected_result": item.frozen_expected_result if frozen else template.expected_result,
        }, var_values, max_lens={"title": 500})
        unresolved_vars += unknown_vars + unavailable_vars

        testcase_id = str(uuid.uuid4())
        testcase = TestCase(
            id=testcase_id,
            engagement_id=engagement_id,
            parent_id=tc_parent_id,
            title=texts["title"],
            category=item.frozen_category if frozen else template.category,
            description=texts["description"],
            steps=texts["steps"],
            expected_result=texts["expected_result"],
            source_runbook_id=runbook.id,
            source_runbook_item_id=item.id,
            # The template and its revision the content came from (the one
            # current when the item was frozen, for a frozen copy).
            source_template_id=item.template_id if template is not None else None,
            source_template_revision=revision_at.get(
                (item.template_id, item.frozen_at if frozen else None)) if template is not None else None,
            created_by=current_user.id,
        )
        db.add(testcase)
        # The template's ATT&CK techniques come along (runbook items have no
        # frozen copy of them, so a frozen item takes its template's current
        # mapping), or the engagement's ATT&CK coverage misses them.
        if template is not None:
            from models.associations import TestCaseAttackTechnique
            for tid in dict.fromkeys(template.attack_technique_ids or []):
                db.add(TestCaseAttackTechnique(testcase_id=testcase_id, technique_id=tid))
        runbook_item_id_to_testcase_id[item.id] = testcase_id
        created_testcases.append(testcase)
        used_template_ids.append(item.template_id)

    # GHSA-7x2f-ff7r-h388 #14 (CWE-696): commit the applied test cases
    # BEFORE the activity-log call. Previously the only commit here was
    # the side-effect one inside create_activity_log; if that log write
    # failed (rare — FK on user_id, unique conflict on the log table,
    # etc.) the applied test cases rolled back with it and the caller
    # got a 500 with all their work reverted. Explicit commit makes the
    # test-case creation the primary transactional unit and reduces the
    # audit-log call to what it should be: a fire-and-forget side
    # effect that can fail without dropping the operator's data.

    # Usage analytics: applying a runbook counts as one runbook use, and each
    # materialized test case counts as a use of its source template. Bound-param
    # SQL so the atomic increments don't bump updated_at (usage isn't an edit).
    if created_testcases:
        await db.execute(
            text("UPDATE runbooks SET usage_count = usage_count + 1 WHERE id = :id")
            .bindparams(id=runbook.id)
        )
        from collections import Counter
        counts = Counter(t for t in used_template_ids if t)
        if counts:
            # One statement for every template (not one per template).
            await db.execute(
                text("UPDATE testcase_templates AS t SET usage_count = t.usage_count + u.n "
                     "FROM unnest(CAST(:ids AS text[]), CAST(:ns AS integer[])) AS u(id, n) WHERE t.id = u.id")
                .bindparams(ids=list(counts), ns=list(counts.values()))
            )

    await db.commit()

    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="applied_runbook",
        resource_type="testcase",
        resource_id=runbook.id,
        resource_name=runbook.name,
        details=f"Applied runbook '{runbook.name}' — created {len(created_testcases)} test cases"
        + (f"; left unresolved: {', '.join('{{ ' + v + ' }}' for v in list(dict.fromkeys(unresolved_vars))[:10])}"
           if unresolved_vars else ""),
    )

    return None
