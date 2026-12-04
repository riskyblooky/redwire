from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from datetime import datetime
from typing import List, Optional
from database import get_db

from models.user import User
from models.report_layout import ReportLayout, ReportSection, SectionType
from models.report_layout_template import ReportLayoutTemplate, ReportLayoutTemplateSection
from schemas.report_layout import (
    ReportLayoutCreate,
    ReportLayoutUpdate,
    ReportLayoutResponse,
    ReportSectionCreate,
)
from auth.dependencies import get_current_user
from auth.rbac import has_engagement_perm, permission_denied
from models.permission import Permission
from utils.timeutil import to_naive_utc
from utils.collaboration import create_activity_log


async def _log_layout(db, user: User, engagement_id: str, action: str, layout_id: str, name: str, details: str):
    """Audit a layout change once it's committed (create_activity_log's contract)."""
    await create_activity_log(db, engagement_id=engagement_id, user_id=user.id, action=action,
                              resource_type="report_layout", resource_id=layout_id, resource_name=name,
                              details=details)

router = APIRouter(prefix="/engagements", tags=["report-layouts"])


async def _check_report_read(user: User, engagement_id: str, db: AsyncSession):
    if not await has_engagement_perm(user, engagement_id, Permission.REPORT_VIEW, db):
        raise permission_denied(Permission.REPORT_VIEW, "view this engagement's report layouts")


async def _check_report_write(user: User, engagement_id: str, db: AsyncSession):
    # Write gate: READ_ONLY_ADMIN views everything but only writes with an explicit grant.
    if not await has_engagement_perm(user, engagement_id, Permission.REPORT_GENERATE, db):
        raise permission_denied(Permission.REPORT_GENERATE, "change this engagement's report layouts")


_naive = to_naive_utc  # updated_at is an instant


def _assert_layout_current(layout: ReportLayout, expected: Optional[datetime]) -> None:
    """Optimistic concurrency for the full-section-list save: the client must
    send the updated_at it loaded, and it must still be current."""
    if expected is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="expected_updated_at is required when replacing sections; send the layout's updated_at as you loaded it.",
        )
    if layout.updated_at and _naive(layout.updated_at) != _naive(expected):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This layout was changed by someone else since you loaded it. Reload it to see their changes.",
        )


def _replace_sections(layout: ReportLayout, sections_data: List[ReportSectionCreate]) -> List[str]:
    """Make the layout's sections match the payload. A payload section carrying
    the id of one of THIS layout's sections updates it in place (so its id, and
    the review threads anchored to it, survive the save); any other section is
    created fresh. Returns the ids of sections that were removed."""
    existing = {s.id: s for s in layout.sections}
    kept: List[ReportSection] = []
    for s in sections_data:
        sec = existing.pop(s.id, None) if s.id else None
        if sec is None:
            sec = ReportSection()
        sec.section_type = SectionType(s.section_type.value)
        sec.title = s.title
        sec.content = s.content or ""
        sec.sort_order = s.sort_order
        sec.classification_level = getattr(s, "classification_level", None)
        sec.classification_suffix = getattr(s, "classification_suffix", None)
        sec.page_break_before = getattr(s, "page_break_before", None)
        kept.append(sec)
    layout.sections[:] = kept  # delete-orphan removes the rest
    return list(existing.keys())


async def _delete_section_threads(db: AsyncSession, section_ids: List[str]) -> None:
    """Drop the discussion threads (and their comments) of removed sections."""
    from utils.thread_cleanup import sweep_threads
    await sweep_threads(db, "report_section", section_ids)


# ── List layouts for an engagement ──
@router.get("/{engagement_id}/report-layouts", response_model=List[ReportLayoutResponse])
async def list_report_layouts(
    engagement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all report layouts for an engagement, ordered by name."""
    await _check_report_read(current_user, engagement_id, db)
    result = await db.execute(
        select(ReportLayout)
        .where(ReportLayout.engagement_id == engagement_id)
        .options(selectinload(ReportLayout.sections))
        .order_by(ReportLayout.name)
    )
    return result.scalars().all()


# ── Get a single layout ──
@router.get("/{engagement_id}/report-layouts/{layout_id}", response_model=ReportLayoutResponse)
async def get_report_layout(
    engagement_id: str,
    layout_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single report layout by ID, including its sections."""
    await _check_report_read(current_user, engagement_id, db)
    result = await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == layout_id, ReportLayout.engagement_id == engagement_id)
        .options(selectinload(ReportLayout.sections))
    )
    layout = result.scalar_one_or_none()
    if not layout:
        raise HTTPException(status_code=404, detail="Report layout not found")
    return layout


# ── Create a new layout ──
async def _unset_layout_defaults(db: AsyncSession, engagement_id: str, exclude_id: str | None = None):
    """One default layout per engagement: clear the others (and flush, so the
    partial unique index sees the old default gone before the new one)."""
    from sqlalchemy import update as _update
    stmt = (_update(ReportLayout)
            .where(ReportLayout.engagement_id == engagement_id, ReportLayout.is_default == True)  # noqa: E712
            .values(is_default=False)
            .execution_options(synchronize_session="fetch"))
    if exclude_id:
        stmt = stmt.where(ReportLayout.id != exclude_id)
    await db.execute(stmt)


@router.post("/{engagement_id}/report-layouts", response_model=ReportLayoutResponse, status_code=status.HTTP_201_CREATED)
async def create_report_layout(
    engagement_id: str,
    data: ReportLayoutCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new report layout with ordered sections for an engagement."""
    await _check_report_write(current_user, engagement_id, db)

    if data.is_default:
        await _unset_layout_defaults(db, engagement_id)
    layout = ReportLayout(
        name=data.name,
        engagement_id=engagement_id,
        is_default=data.is_default,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    for s in data.sections:
        layout.sections.append(ReportSection(
            section_type=SectionType(s.section_type.value),
            title=s.title,
            content=s.content or "",
            sort_order=s.sort_order,
            classification_level=getattr(s, "classification_level", None),
            classification_suffix=getattr(s, "classification_suffix", None),
            page_break_before=getattr(s, "page_break_before", None),
        ))

    db.add(layout)
    await db.commit()
    await db.refresh(layout)
    await _log_layout(db, current_user, engagement_id, "created_report_layout", layout.id, layout.name,
                      f"Created report layout: {layout.name}")
    # Reload with sections
    result = await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == layout.id)
        .options(selectinload(ReportLayout.sections))
    )
    return result.scalar_one()


# ── Update a layout (full section replace) ──
@router.put("/{engagement_id}/report-layouts/{layout_id}", response_model=ReportLayoutResponse)
async def update_report_layout(
    engagement_id: str,
    layout_id: str,
    data: ReportLayoutUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a report layout's name, default flag, and/or replace its sections."""
    await _check_report_write(current_user, engagement_id, db)

    result = await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == layout_id, ReportLayout.engagement_id == engagement_id)
        .options(selectinload(ReportLayout.sections))
    )
    layout = result.scalar_one_or_none()
    if not layout:
        raise HTTPException(status_code=404, detail="Report layout not found")

    from utils.partial_update import sent_fields
    sent = sent_fields(data, required=('name', 'is_default', 'sections'))
    if "name" in sent:
        layout.name = data.name
    if "is_default" in sent:
        if data.is_default and not layout.is_default:
            await _unset_layout_defaults(db, layout.engagement_id, exclude_id=layout.id)
        layout.is_default = data.is_default
    if "sections" in sent:
        _assert_layout_current(layout, data.expected_updated_at)
        await _delete_section_threads(db, _replace_sections(layout, data.sections))

    layout.updated_by = current_user.id
    # Stamp explicitly: onupdate only fires when a column of the layout row
    # itself changed, and a sections-only save by the same user changes
    # none — the version the concurrency check compares must move anyway.
    layout.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(layout)
    await _log_layout(db, current_user, engagement_id, "updated_report_layout", layout.id, layout.name,
                      f"Updated report layout: {layout.name}")

    result = await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == layout.id)
        .options(selectinload(ReportLayout.sections))
    )
    return result.scalar_one()


# ── Delete a layout ──
@router.delete("/{engagement_id}/report-layouts/{layout_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_report_layout(
    engagement_id: str,
    layout_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a report layout and its sections."""
    await _check_report_write(current_user, engagement_id, db)

    result = await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == layout_id, ReportLayout.engagement_id == engagement_id)
        .options(selectinload(ReportLayout.sections))
    )
    layout = result.scalar_one_or_none()
    if not layout:
        raise HTTPException(status_code=404, detail="Report layout not found")

    await _delete_section_threads(db, [s.id for s in layout.sections])
    layout_id_val, layout_name = layout.id, layout.name
    await db.delete(layout)
    await db.commit()
    await _log_layout(db, current_user, engagement_id, "deleted_report_layout", layout_id_val, layout_name,
                      f"Deleted report layout: {layout_name}")
    return None


# ── Import layout from a template ──
@router.post("/{engagement_id}/report-layouts/from-template/{template_id}", response_model=ReportLayoutResponse, status_code=status.HTTP_201_CREATED)
async def import_layout_from_template(
    engagement_id: str,
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new report layout by importing sections from a layout template."""
    await _check_report_write(current_user, engagement_id, db)

    # Fetch template
    tmpl_result = await db.execute(
        select(ReportLayoutTemplate)
        .where(ReportLayoutTemplate.id == template_id)
        .options(selectinload(ReportLayoutTemplate.sections))
    )
    template = tmpl_result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Report layout template not found")

    # Create layout from template
    layout = ReportLayout(
        name=template.name,
        engagement_id=engagement_id,
        is_default=False,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    for ts in template.sections:
        layout.sections.append(ReportSection(
            section_type=ts.section_type,
            title=ts.title,
            content=ts.content or "",
            sort_order=ts.sort_order,
        ))

    db.add(layout)
    await db.commit()
    await db.refresh(layout)
    await _log_layout(db, current_user, engagement_id, "created_report_layout", layout.id, layout.name,
                      f"Created report layout from template: {template.name}")

    result = await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == layout.id)
        .options(selectinload(ReportLayout.sections))
    )
    return result.scalar_one()
