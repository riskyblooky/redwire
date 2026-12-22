from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from typing import List
from database import get_db

from models.user import User
from models.report_layout import ReportLayout
from models.report_layout_template import ReportLayoutTemplate, ReportLayoutTemplateSection
from schemas.report_layout import (
    ReportLayoutTemplateCreate,
    ReportLayoutTemplateUpdate,
    ReportLayoutTemplateResponse,
)
from auth.dependencies import get_current_user
from auth.rbac import has_engagement_perm, permission_denied
from models.permission import Permission
from auth.permissions import require_global_permission
from routers.report_layouts import normalise_sections
from utils.collaboration import create_activity_log
from utils.reports.blocks import sections as block_sections

router = APIRouter(prefix="/report-layout-templates", tags=["report-layout-templates"])

# System templates (is_system, seeded with a slug: the starting layouts of
# docs/report-engine-weasyprint.md 9.7) can be edited like any template but
# not deleted, and their slug is not writable through the API: the seeder
# finds them by it. A copy (create from it, or from a layout made from it)
# is an ordinary template.


async def _log_template(db, user: User, action: str, template: ReportLayoutTemplate, details: str):
    """Global audit entry (templates belong to no engagement)."""
    await create_activity_log(db, engagement_id=None, user_id=user.id, action=action,
                              resource_type="report_layout_template", resource_id=template.id,
                              resource_name=template.name, details=details)


def _replace_template_sections(template: ReportLayoutTemplate, sections: list):
    """Make the template's sections the (normalised) payload."""
    template.sections.clear()
    for d in sections:
        template.sections.append(block_sections.apply(ReportLayoutTemplateSection(), d))


async def _reload(db: AsyncSession, template_id: str) -> ReportLayoutTemplate:
    result = await db.execute(
        select(ReportLayoutTemplate)
        .where(ReportLayoutTemplate.id == template_id)
        .options(selectinload(ReportLayoutTemplate.sections))
    )
    return result.scalar_one()


@router.get("", response_model=List[ReportLayoutTemplateResponse])
async def list_report_layout_templates(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get all report layout templates."""
    result = await db.execute(
        select(ReportLayoutTemplate)
        .options(selectinload(ReportLayoutTemplate.sections))
        .order_by(ReportLayoutTemplate.name)
    )
    return result.scalars().all()


@router.get("/{template_id}", response_model=ReportLayoutTemplateResponse)
async def get_report_layout_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a specific report layout template."""
    result = await db.execute(
        select(ReportLayoutTemplate)
        .where(ReportLayoutTemplate.id == template_id)
        .options(selectinload(ReportLayoutTemplate.sections))
    )
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Report layout template not found")
    return template


@router.post("", response_model=ReportLayoutTemplateResponse, status_code=status.HTTP_201_CREATED)
async def create_report_layout_template(
    data: ReportLayoutTemplateCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new report layout template. Admin/Team Lead only."""
    await require_global_permission(Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, current_user, db, "manage report layout templates")

    sections = await normalise_sections(db, data.sections)
    template = ReportLayoutTemplate(
        name=data.name,
        description=data.description,
        settings=data.settings.model_dump() if data.settings else None,
        engagement_types=data.engagement_types,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    _replace_template_sections(template, sections)

    db.add(template)
    await db.commit()
    await db.refresh(template)
    await _log_template(db, current_user, "created_report_layout_template", template,
                        f"Created report layout template: {template.name}")
    return await _reload(db, template.id)


@router.post("/from-layout/{layout_id}", response_model=ReportLayoutTemplateResponse,
             status_code=status.HTTP_201_CREATED)
async def save_layout_as_template(
    layout_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save an engagement's report layout as a template: every block with its
    options, library links, marking and page breaks, and the layout's
    settings. Needs template management and read access to the layout's
    engagement."""
    await require_global_permission(Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, current_user, db, "manage report layout templates")
    layout = (await db.execute(
        select(ReportLayout).where(ReportLayout.id == layout_id).options(selectinload(ReportLayout.sections))
    )).scalar_one_or_none()
    if not layout:
        raise HTTPException(status_code=404, detail="Report layout not found")
    if not await has_engagement_perm(current_user, layout.engagement_id, Permission.REPORT_VIEW, db):
        raise permission_denied(Permission.REPORT_VIEW, "view this engagement's report layouts")
    template = ReportLayoutTemplate(
        name=layout.name[:255],
        settings=layout.settings,
        created_by=current_user.id,
        updated_by=current_user.id,
    )
    for s in sorted(layout.sections, key=lambda x: x.sort_order):
        template.sections.append(ReportLayoutTemplateSection(**block_sections.copy_fields(s)))
    db.add(template)
    await db.commit()
    await db.refresh(template)
    await _log_template(db, current_user, "created_report_layout_template", template,
                        f"Saved report layout '{layout.name}' as a template")
    return await _reload(db, template.id)


@router.put("/{template_id}", response_model=ReportLayoutTemplateResponse)
async def update_report_layout_template(
    template_id: str,
    data: ReportLayoutTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a report layout template. Admin/Team Lead only."""
    await require_global_permission(Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, current_user, db, "manage report layout templates")

    result = await db.execute(
        select(ReportLayoutTemplate)
        .where(ReportLayoutTemplate.id == template_id)
        .options(selectinload(ReportLayoutTemplate.sections))
    )
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Report layout template not found")

    from utils.partial_update import sent_fields
    sent = sent_fields(data, required=('name', 'sections'))
    if "sections" in sent:
        sections = await normalise_sections(db, data.sections, template.sections)
    if "name" in sent:
        template.name = data.name
    if "description" in sent:
        template.description = data.description
    if "settings" in sent:
        template.settings = data.settings.model_dump() if data.settings else None
    if "engagement_types" in sent:
        template.engagement_types = data.engagement_types
    if "sections" in sent:
        _replace_template_sections(template, sections)

    template.updated_by = current_user.id
    await db.commit()
    await db.refresh(template)
    await _log_template(db, current_user, "updated_report_layout_template", template,
                        f"Updated report layout template: {template.name}")
    return await _reload(db, template.id)


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_report_layout_template(
    template_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a report layout template. Admin/Team Lead only."""
    await require_global_permission(Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, current_user, db, "manage report layout templates")

    result = await db.execute(
        select(ReportLayoutTemplate)
        .where(ReportLayoutTemplate.id == template_id)
    )
    template = result.scalar_one_or_none()
    if not template:
        raise HTTPException(status_code=404, detail="Report layout template not found")
    if template.is_system:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This is a built-in starting layout: it can be edited but not deleted.")

    tid, tname = template.id, template.name
    await db.delete(template)
    await db.commit()
    await create_activity_log(db, engagement_id=None, user_id=current_user.id,
                              action="deleted_report_layout_template", resource_type="report_layout_template",
                              resource_id=tid, resource_name=tname, details=f"Deleted report layout template: {tname}")
    return None
