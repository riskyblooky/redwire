from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from datetime import datetime
from typing import List, Optional
from database import get_db

from models.user import User
from models.report_layout import ReportLayout, ReportSection, SectionType
from models.report_layout_template import ReportLayoutTemplate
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
from utils.reports import blocks as report_blocks
from utils.reports.blocks import sections as block_sections


async def normalise_sections(db: AsyncSession, items, existing_rows=()) -> list:
    """The section list as stored (block types derived for old clients,
    options validated, library links checked): 422 on anything wrong."""
    from models.report_content_item import ReportContentItem
    try:
        out = block_sections.normalise(items, existing_rows)
    except report_blocks.BlockOptionsError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))
    refs = {d['content_ref_id'] for d in out if d['content_ref_id']}
    if refs:
        found = set((await db.execute(select(ReportContentItem.id).where(ReportContentItem.id.in_(refs))))
                    .scalars().all())
        missing = block_sections.missing_content_refs(out, found)
        if missing:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail=f"Unknown content library item: {', '.join(missing)}.")
    return out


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


def _replace_sections(layout: ReportLayout, sections_data: List[dict]) -> List[str]:
    """Make the layout's sections match the payload (already normalised). A
    payload section carrying the id of one of THIS layout's sections updates
    it in place (so its id, and the review threads anchored to it, survive
    the save); any other section is created fresh. Returns the ids of
    sections that were removed."""
    existing = {s.id: s for s in layout.sections}
    kept: List[ReportSection] = []
    for d in sections_data:
        sec = existing.pop(d["id"], None) if d["id"] else None
        if sec is None:
            sec = ReportSection()
        block_sections.apply(sec, d)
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

    sections = await normalise_sections(db, data.sections)
    if data.is_default:
        await _unset_layout_defaults(db, engagement_id)
    layout = ReportLayout(
        name=data.name,
        engagement_id=engagement_id,
        is_default=data.is_default,
        settings=data.settings.model_dump() if data.settings else None,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    for d in sections:
        layout.sections.append(block_sections.apply(ReportSection(), d))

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
    if "sections" in sent:
        _assert_layout_current(layout, data.expected_updated_at)
        new_sections = await normalise_sections(db, data.sections, layout.sections)
    if "settings" in sent:
        layout.settings = data.settings.model_dump() if data.settings else None
    if "name" in sent:
        layout.name = data.name
    if "is_default" in sent:
        if data.is_default and not layout.is_default:
            await _unset_layout_defaults(db, layout.engagement_id, exclude_id=layout.id)
        layout.is_default = data.is_default
    if "sections" in sent:
        await _delete_section_threads(db, _replace_sections(layout, new_sections))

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
        settings=template.settings,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    # Blocks, options, library links, marking and page breaks carry over.
    for ts in template.sections:
        layout.sections.append(ReportSection(**block_sections.copy_fields(ts)))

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
