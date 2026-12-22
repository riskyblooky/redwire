"""The report content library (docs/report-engine-weasyprint.md 9.5).

Text maintained once (methodology, disclaimers, severity definitions, the
legal paragraph) that text blocks link to (``content_ref_id``): a linked
block prints the item's current text when the report is generated.

- ``GET /report-content`` (``?q=`` searches name, description and text),
  ``GET /report-content/{id}``: any signed-in user (anyone who can edit a
  layout can link an item);
- ``POST``, ``PUT``, ``DELETE``: the global ``manage_report_layout_templates``
  permission, as for layout templates.

Deleting an item first copies its text into every block that links to it,
in engagement layouts and in layout templates, in the same transaction, so
no layout loses content. Items RedWire seeds (``is_system``, found by
``slug``) can be edited but not deleted.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.permissions import require_global_permission
from database import get_db
from models.permission import Permission
from models.report_content_item import ReportContentItem
from models.report_layout import ReportSection
from models.report_layout_template import ReportLayoutTemplateSection
from models.user import User
from schemas.report_content import (
    ReportContentItemCreate,
    ReportContentItemResponse,
    ReportContentItemUpdate,
)
from utils.collaboration import create_activity_log

router = APIRouter(prefix="/report-content", tags=["report-content"])

_ACTION = "manage the report content library"


async def _usage(db: AsyncSession, ids: list[str]) -> tuple[dict, dict]:
    if not ids:
        return {}, {}
    layouts = dict((await db.execute(
        select(ReportSection.content_ref_id, func.count()).where(ReportSection.content_ref_id.in_(ids))
        .group_by(ReportSection.content_ref_id))).all())
    templates = dict((await db.execute(
        select(ReportLayoutTemplateSection.content_ref_id, func.count())
        .where(ReportLayoutTemplateSection.content_ref_id.in_(ids))
        .group_by(ReportLayoutTemplateSection.content_ref_id))).all())
    return layouts, templates


def _out(item: ReportContentItem, layouts: dict, templates: dict) -> ReportContentItemResponse:
    return ReportContentItemResponse(
        id=item.id, name=item.name, description=item.description, content=item.content or "",
        tags=list(item.tags or []) or None, is_system=bool(item.is_system), slug=item.slug,
        used_in_layouts=int(layouts.get(item.id, 0)), used_in_templates=int(templates.get(item.id, 0)),
        created_at=item.created_at, updated_at=item.updated_at,
        created_by=item.created_by, updated_by=item.updated_by)


async def _one(db: AsyncSession, item_id: str) -> ReportContentItem:
    item = await db.get(ReportContentItem, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library item not found")
    return item


async def _log(db: AsyncSession, user: User, action: str, item_id: str, name: str, details: str):
    """Global audit entry (the library belongs to no engagement)."""
    await create_activity_log(db, engagement_id=None, user_id=user.id, action=action,
                              resource_type="report_content_item", resource_id=item_id,
                              resource_name=name, details=details)


def _tags(tags: Optional[list]) -> Optional[list]:
    out = list(dict.fromkeys(t for t in (tags or []) if t))
    return out or None


@router.get("", response_model=List[ReportContentItemResponse])
async def list_report_content(
    q: Optional[str] = Query(None, max_length=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Every library item, system items first, then by name. ``q``: a
    case-insensitive match on the name, description or text."""
    stmt = select(ReportContentItem)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(ReportContentItem.name.ilike(like), ReportContentItem.description.ilike(like),
                              ReportContentItem.content.ilike(like)))
    rows = (await db.execute(stmt.order_by(ReportContentItem.is_system.desc(), ReportContentItem.name,
                                           ReportContentItem.id))).scalars().all()
    layouts, templates = await _usage(db, [r.id for r in rows])
    return [_out(r, layouts, templates) for r in rows]


@router.get("/{content_item_id}", response_model=ReportContentItemResponse)
async def get_report_content(
    content_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One library item, with how many layout and template blocks print it."""
    item = await _one(db, content_item_id)
    layouts, templates = await _usage(db, [item.id])
    return _out(item, layouts, templates)


@router.post("", response_model=ReportContentItemResponse, status_code=status.HTTP_201_CREATED)
async def create_report_content(
    body: ReportContentItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a library item (markdown, may use report variables). Needs
    manage_report_layout_templates."""
    await require_global_permission(Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, current_user, db, _ACTION)
    item = ReportContentItem(name=body.name.strip(), description=body.description, content=body.content or "",
                             tags=_tags(body.tags), is_system=False,
                             created_by=current_user.id, updated_by=current_user.id)
    db.add(item)
    await db.commit()
    await db.refresh(item)
    await _log(db, current_user, "created_report_content_item", item.id, item.name,
               f"Created report library item: {item.name}")
    return _out(item, {}, {})


@router.put("/{content_item_id}", response_model=ReportContentItemResponse)
async def update_report_content(
    content_item_id: str,
    body: ReportContentItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change an item. Every block linking it prints the new text from the
    next report on. System items can be edited too."""
    await require_global_permission(Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, current_user, db, _ACTION)
    item = await _one(db, content_item_id)
    sent = body.model_fields_set
    if "name" in sent and body.name is not None:
        item.name = body.name.strip()
    if "description" in sent:
        item.description = body.description
    if "content" in sent and body.content is not None:
        item.content = body.content
    if "tags" in sent:
        item.tags = _tags(body.tags)
    item.updated_by = current_user.id
    await db.commit()
    await db.refresh(item)
    await _log(db, current_user, "updated_report_content_item", item.id, item.name,
               f"Updated report library item: {item.name}")
    layouts, templates = await _usage(db, [item.id])
    return _out(item, layouts, templates)


@router.delete("/{content_item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_report_content(
    content_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an item. Every text block linking it (in engagement layouts and
    in layout templates) first gets a copy of its text and loses the link,
    in the same transaction, so no layout loses content (the counts are in
    the activity log). System items: 409."""
    await require_global_permission(Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, current_user, db, _ACTION)
    item = await _one(db, content_item_id)
    if item.is_system:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This is a built-in library item: it can be edited but not deleted.")
    name, text = item.name, item.content or ""
    copied = []
    for model in (ReportSection, ReportLayoutTemplateSection):
        res = await db.execute(
            update(model).where(model.content_ref_id == item.id)
            .values(content=text, content_ref_id=None).execution_options(synchronize_session=False))
        copied.append(res.rowcount or 0)
    await db.delete(item)
    await db.commit()
    await _log(db, current_user, "deleted_report_content_item", content_item_id, name,
               f"Deleted report library item: {name} (text copied into {copied[0]} layout and "
               f"{copied[1]} template blocks)")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
