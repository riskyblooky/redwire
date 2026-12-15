from fastapi import APIRouter, Depends, HTTPException, status, Query, Response
from auth.rbac import permission_denied
from utils import listing
from schemas.page import Page
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, text
from typing import List, Optional
from datetime import datetime
from database import get_db
from utils import template_revisions

from models.user import User
from models.permission import Permission
from auth.permissions import (
    has_global_permission, has_global_permission_or_auditor, require_global_permission,
)
from models.template_status import TemplateStatus
from models.testcase_template import TestCaseTemplate
from schemas.testcase_template import (
    TestCaseTemplateCreate,
    TestCaseTemplateUpdate,
    TestCaseTemplateResponse,
)
from schemas.template_workflow import TemplateRejectRequest, TemplateApproveRequest
from utils.template_workflow import (
    enforce_approve_workflow, notify_author, notify_curators, review_required, visible_statuses_clause,
)
from auth.dependencies import get_current_user

from schemas.system import TemplateUsage

router = APIRouter(prefix="/testcase-templates", tags=["testcase-templates"])


# Curating the shared test-case-template library (approve / publish / edit-published /
# unpublish / archive) is the global MANAGE_TESTCASE_TEMPLATES permission, delegable via a
# group grant (ADMIN holds it; READ_ONLY_ADMIN does not). SUBMITTED
# items are read by the curators plus the auditor
# (has_global_permission_or_auditor).


@router.get("", response_model=Page[TestCaseTemplateResponse])
async def get_testcase_templates(
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    category: Optional[List[str]] = Query(None),
    status_filter: Optional[TemplateStatus] = Query(None, alias="status"),
    mine: bool = Query(False, description="Only the caller's own"),
    unused: bool = Query(False, description="Only templates never used (never applied, no test case made from one)"),
    stale: bool = Query(False, description="Only templates not updated in the last 12 months"),
    page: listing.ListParams = Depends(listing.list_params(default_limit=100)),
):
    """List test case templates the user is allowed to see.

    Visibility:
      - PUBLISHED: everyone
      - DRAFT: only the creator
      - SUBMITTED: creator + manage roles (ADMIN, TEAM_LEAD)
      - ARCHIVED: everyone, but only when asked for with ``status=ARCHIVED``
    """
    visibility = visible_statuses_clause(TestCaseTemplate, current_user.id, await has_global_permission_or_auditor(current_user, Permission.MANAGE_TESTCASE_TEMPLATES, db), status_filter)

    base = select(TestCaseTemplate).where(visibility)
    if category:
        base = base.where(TestCaseTemplate.category.in_(category))
    if status_filter:
        base = base.where(TestCaseTemplate.status == status_filter)
    if mine:
        base = base.where(TestCaseTemplate.created_by == current_user.id)
    if unused or stale:
        from models.testcase import TestCase
        base = base.where(*template_revisions.library_filters(TestCaseTemplate, TestCase.source_template_id, unused, stale))
    if page.q:
        base = base.where(listing.search_clause(page.q, [TestCaseTemplate.title, TestCaseTemplate.category, TestCaseTemplate.description]))

    # Total (pre-pagination) for the paging controls, in X-Total-Count.
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    listing.set_total(response, total, page)

    sort_map = {
        "title": TestCaseTemplate.title,
        "status": TestCaseTemplate.status,
        "category": TestCaseTemplate.category,
        "updated_at": TestCaseTemplate.updated_at,
        "usage_count": TestCaseTemplate.usage_count,
    }
    # Sorts by name are case-insensitive; a search ranks whole matches first.
    sort_map["title"] = func.lower(TestCaseTemplate.title)
    rank = listing.search_rank(page.q, [TestCaseTemplate.title]) if page.q else None
    order = listing.order_keys(page, sort_map, default="title", default_descending=False, pk=TestCaseTemplate.id, rank=rank)

    result = await db.execute(base.order_by(*order).offset(page.skip).limit(page.limit))
    return listing.page(result.scalars().all(), page)


async def _get_visible_template(
    template_id: str, db: AsyncSession, current_user: User
) -> TestCaseTemplate:
    result = await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    if template.status in (TemplateStatus.PUBLISHED, TemplateStatus.ARCHIVED):
        return template
    if template.created_by == current_user.id:
        return template
    if template.status == TemplateStatus.SUBMITTED and await has_global_permission_or_auditor(current_user, Permission.MANAGE_TESTCASE_TEMPLATES, db):
        return template
    raise HTTPException(status_code=404, detail="Template not found")


@router.get("/{template_id}", response_model=TestCaseTemplateResponse)
async def get_testcase_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One test case template, if the caller may see it (published, or their own / reviewable
    draft)."""
    return await _get_visible_template(template_id, db, current_user)


@router.post("", response_model=TestCaseTemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_testcase_template(
    template_data: TestCaseTemplateCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new test case template. Any authenticated user — starts as DRAFT."""
    new_template = TestCaseTemplate(
        **template_data.model_dump(),
        created_by=current_user.id,
        status=TemplateStatus.DRAFT,
    )
    db.add(new_template)
    await db.commit()
    await db.refresh(new_template)
    return new_template


@router.put("/{template_id}", response_model=TestCaseTemplateResponse)
async def update_testcase_template(
    template_id: str,
    template_data: TestCaseTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a test case template. SUBMITTED is locked. DRAFT: creator+manage. PUBLISHED: manage only."""
    result = await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    if template.status == TemplateStatus.SUBMITTED:
        raise HTTPException(
            status_code=409,
            detail="Submitted templates are locked. Withdraw or reject the submission to edit.",
        )
    if template.status == TemplateStatus.ARCHIVED:
        raise HTTPException(status_code=409, detail="Archived templates are read-only. Unarchive it to edit.")

    if template.status == TemplateStatus.DRAFT:
        if template.created_by != current_user.id and not await has_global_permission(current_user, Permission.MANAGE_TESTCASE_TEMPLATES, db):
            raise HTTPException(status_code=403, detail="Only the creator can edit a draft")
    else:  # PUBLISHED
        await require_global_permission(Permission.MANAGE_TESTCASE_TEMPLATES, current_user, db, "edit a published test case template")

    for field, value in template_data.model_dump(exclude_unset=True).items():
        setattr(template, field, value)

    template.updated_by = current_user.id
    if template.status == TemplateStatus.PUBLISHED:
        # A published template's edit is a new revision (when the content changed).
        await template_revisions.record_revision(db, "testcase", template, current_user.id, "edited")

    await db.commit()
    await db.refresh(template)
    return template


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_testcase_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a test case template. SUBMITTED is blocked."""
    result = await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    if template.status == TemplateStatus.SUBMITTED:
        raise HTTPException(
            status_code=409,
            detail="Submitted templates cannot be deleted. Withdraw or reject the submission first.",
        )

    # The creator may delete their own draft; anything else (someone else's
    # draft, a published template) takes the manage permission — not the
    # ADMIN role name.
    own_draft = template.status == TemplateStatus.DRAFT and template.created_by == current_user.id
    if not own_draft and not await has_global_permission(current_user, Permission.MANAGE_TESTCASE_TEMPLATES, db):
        raise HTTPException(
            status_code=403,
            detail="Only the creator can delete a draft" if template.status == TemplateStatus.DRAFT
            else permission_denied(Permission.MANAGE_TESTCASE_TEMPLATES, "delete a published test case template").detail,
        )

    # runbook_items.template_id cascades on delete, so deleting a template
    # in use would silently strip it out of every runbook (approved ones
    # included). Refuse and say where it's used.
    from models.runbook import Runbook, RunbookItem
    used_in = (await db.execute(
        select(Runbook.name).join(RunbookItem, RunbookItem.runbook_id == Runbook.id)
        .where(RunbookItem.template_id == template_id).distinct().order_by(Runbook.name)
    )).scalars().all()
    if used_in:
        shown = ", ".join(used_in[:5]) + (f" and {len(used_in) - 5} more" if len(used_in) > 5 else "")
        raise HTTPException(
            status_code=409,
            detail=f"This template is used in {len(used_in)} runbook(s): {shown}. Remove it from them first.",
        )

    await template_revisions.delete_revisions(db, "testcase", template.id)
    await db.delete(template)
    await db.commit()
    return None


# ── Workflow transitions ──────────────────────────────────────────────────

@router.post("/{template_id}/submit", response_model=TestCaseTemplateResponse)
async def submit_testcase_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit a draft for review (DRAFT → SUBMITTED), or publish it directly
    when the library doesn't require review. Creator only."""
    result = await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    if template.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Only the creator can submit a draft")
    if template.status != TemplateStatus.DRAFT:
        raise HTTPException(status_code=409, detail=f"Cannot submit a template in {template.status.value} state")

    template.review_note = None
    template.updated_by = current_user.id
    if not await review_required(db, "testcase"):
        # Review is off for this library: the author's submit publishes.
        template.status = TemplateStatus.PUBLISHED
        template.published_at = datetime.utcnow()
        template.published_by = current_user.id
        await template_revisions.record_revision(db, "testcase", template, current_user.id, "published")
        await db.commit()
        await db.refresh(template)
        return template

    template.status = TemplateStatus.SUBMITTED
    template.submitted_at = datetime.utcnow()
    await db.commit()
    await db.refresh(template)
    await notify_curators(db, "testcase", Permission.MANAGE_TESTCASE_TEMPLATES, template, current_user.id)
    await db.commit()
    return template


@router.post("/{template_id}/withdraw", response_model=TestCaseTemplateResponse)
async def withdraw_testcase_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Withdraw a submission back to draft (SUBMITTED → DRAFT). Creator only."""
    result = await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    if template.created_by != current_user.id:
        raise HTTPException(status_code=403, detail="Only the creator can withdraw a submission")
    if template.status != TemplateStatus.SUBMITTED:
        raise HTTPException(status_code=409, detail=f"Cannot withdraw a template in {template.status.value} state")

    template.status = TemplateStatus.DRAFT
    template.submitted_at = None
    template.updated_by = current_user.id

    await db.commit()
    await db.refresh(template)
    return template


@router.post("/{template_id}/approve", response_model=TestCaseTemplateResponse)
async def approve_testcase_template(
    template_id: str,
    payload: Optional[TemplateApproveRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Approve and publish (DRAFT or SUBMITTED → PUBLISHED). Manage roles only."""
    await require_global_permission(Permission.MANAGE_TESTCASE_TEMPLATES, current_user, db, "publish test case templates")

    result = await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    enforce_approve_workflow(template, current_user, payload, "testcase-template")
    if template.status not in (TemplateStatus.DRAFT, TemplateStatus.SUBMITTED):
        raise HTTPException(status_code=409, detail=f"Cannot publish a template in {template.status.value} state")

    was_submitted = template.status == TemplateStatus.SUBMITTED
    template.status = TemplateStatus.PUBLISHED
    template.published_at = datetime.utcnow()
    template.published_by = current_user.id
    template.review_note = None
    template.updated_by = current_user.id
    await template_revisions.record_revision(db, "testcase", template, current_user.id, "published")

    await db.commit()
    await db.refresh(template)
    if was_submitted:
        await notify_author(db, "testcase", template, current_user.id, approved=True)
        await db.commit()
    return template


@router.post("/{template_id}/reject", response_model=TestCaseTemplateResponse)
async def reject_testcase_template(
    template_id: str,
    payload: TemplateRejectRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reject a submission with feedback (SUBMITTED → DRAFT). Manage roles only."""
    await require_global_permission(Permission.MANAGE_TESTCASE_TEMPLATES, current_user, db, "reject test case template submissions")

    result = await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    if template.status != TemplateStatus.SUBMITTED:
        raise HTTPException(status_code=409, detail="Only submitted templates can be rejected")

    template.status = TemplateStatus.DRAFT
    template.submitted_at = None
    template.review_note = payload.review_note
    template.updated_by = current_user.id

    await db.commit()
    await db.refresh(template)
    await notify_author(db, "testcase", template, current_user.id, approved=False, note=payload.review_note)
    await db.commit()
    return template


@router.post("/{template_id}/unpublish", response_model=TestCaseTemplateResponse)
async def unpublish_testcase_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unpublish (PUBLISHED → DRAFT for the creator, else → SUBMITTED). Manage roles only."""
    await require_global_permission(Permission.MANAGE_TESTCASE_TEMPLATES, current_user, db, "unpublish test case templates")

    result = await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    if template.status != TemplateStatus.PUBLISHED:
        raise HTTPException(status_code=409, detail="Only published templates can be unpublished")

    # A draft is visible only to its creator, so unpublishing someone else's
    # template (or a seeded one, with no creator) to DRAFT left it where no
    # manager could see, re-publish or delete it. It goes back to the review
    # queue instead (creator + managers see it; the creator can withdraw it
    # to edit). A manager unpublishing their own template gets a draft.
    if template.created_by == current_user.id:
        template.status = TemplateStatus.DRAFT
        template.submitted_at = None
    else:
        template.status = TemplateStatus.SUBMITTED
        template.submitted_at = datetime.utcnow()
    template.published_at = None
    template.published_by = None
    template.updated_by = current_user.id

    await db.commit()
    await db.refresh(template)
    return template


async def _set_archived(template_id: str, archived: bool, db: AsyncSession, current_user: User) -> TestCaseTemplate:
    await require_global_permission(Permission.MANAGE_TESTCASE_TEMPLATES, current_user, db, "archive or unarchive test case templates")
    template = (await db.execute(select(TestCaseTemplate).where(TestCaseTemplate.id == template_id))).scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    want_from = TemplateStatus.PUBLISHED if archived else TemplateStatus.ARCHIVED
    if template.status != want_from:
        raise HTTPException(status_code=409, detail=(
            "Only published templates can be archived" if archived else "Only archived templates can be unarchived"))
    template.status = TemplateStatus.ARCHIVED if archived else TemplateStatus.PUBLISHED
    template.updated_by = current_user.id
    await db.commit()
    await db.refresh(template)
    return template


@router.post("/{template_id}/archive", response_model=TestCaseTemplateResponse)
async def archive_testcase_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Retire a published template (PUBLISHED → ARCHIVED): hidden from the
    picker and default lists; records made from it keep working."""
    return await _set_archived(template_id, True, db, current_user)


@router.post("/{template_id}/unarchive", response_model=TestCaseTemplateResponse)
async def unarchive_testcase_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Bring an archived template back (ARCHIVED → PUBLISHED)."""
    return await _set_archived(template_id, False, db, current_user)


@router.post("/{template_id}/use", response_model=TemplateUsage)
async def mark_template_used(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Increment a test-case template's usage counter — called when the template
    is applied via the picker. Bound-param SQL so the atomic increment doesn't
    bump updated_at (usage isn't an edit)."""
    # Same visibility gate as the list/read endpoints — a template the caller
    # can't see 404s before the counter bump, so /use can't act as an existence
    # oracle for (or mutate) someone else's private draft.
    tmpl = (await db.execute(
        select(TestCaseTemplate).where(TestCaseTemplate.id == template_id)
    )).scalar_one_or_none()
    if tmpl is None or not (
        tmpl.status == TemplateStatus.PUBLISHED
        or tmpl.created_by == current_user.id
        or (tmpl.status == TemplateStatus.SUBMITTED and await has_global_permission(current_user, Permission.MANAGE_TESTCASE_TEMPLATES, db))
    ):
        raise HTTPException(status_code=404, detail="Template not found")
    row = (await db.execute(
        text("UPDATE testcase_templates SET usage_count = usage_count + 1 "
             "WHERE id = :id RETURNING usage_count").bindparams(id=template_id)
    )).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Template not found")
    await db.commit()
    return {"id": template_id, "usage_count": row[0]}
