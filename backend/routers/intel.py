import os
import re

from utils.link_visibility import can_view_record
from fastapi import APIRouter, Depends, HTTPException, Response, status, Query, UploadFile, File as FastAPIFile
from utils import listing
from auth.rbac import has_engagement_perm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload
from typing import Literal, List, Optional

from database import get_db
from auth.dependencies import get_current_user
from auth.permissions import require_global_permission
from models.user import User
from models.permission import Permission
from models.intel_item import IntelItem
from models.intel_attachment import IntelAttachment
from models.intel_feed import IntelFeed
from models.finding import Finding
from models.testcase import TestCase
from models.note import Note
from models.associations import IntelItemFinding, IntelItemTestCase, IntelItemNote
from schemas.intel import (
    IntelItemCreate, IntelItemUpdate, IntelItemResponse, IntelItemDetailResponse,
    IntelFeedCreate, IntelFeedResponse, IntelFeedUpdate,
    IntelLinkRequest, IntelLinkedEntitySummary, IntelAttachmentResponse,
)
from utils.storage import storage_service
from botocore.exceptions import ClientError
from fastapi.responses import StreamingResponse
from utils.uploads import (
    MAX_INTEL_ATTACHMENT_BYTES,
    content_disposition_attachment,
    read_upload_capped,
    sanitize_original_filename,
)

import logging
from utils import storage_tx
from utils.timeutil import to_naive_utc
from utils.collaboration import broadcast_live

logger = logging.getLogger(__name__)

from schemas.page import Page


from schemas.intel import FeedRefresh


router = APIRouter(prefix="/intel", tags=["intelligence"])


# ── Intel Items CRUD ─────────────────────────────────────────────


async def _notify_intel_change():
    """Live 'intel changed' nudge so open Intelligence pages refresh. Intel
    is global, so like infra it goes to dashboard/global; it carries no data."""
    await broadcast_live("dashboard", "global", "intel_updated")

@router.get("/items", response_model=Page[IntelItemResponse])
async def list_intel_items(
    response: Response,
    item_type: Optional[List[str]] = Query(None),
    severity: Optional[List[str]] = Query(None),
    page: listing.ListParams = Depends(listing.list_params(default_limit=50, max_limit=500)),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List intel items with server-side search, filtering, sorting, and
    pagination; the total is in the body and X-Total-Count."""
    await require_global_permission(Permission.INTEL_VIEW, current_user, db)
    filters = []
    if page.q:
        filters.append(listing.search_clause(page.q, [IntelItem.title, IntelItem.cve_id, IntelItem.content]))
    if item_type:
        filters.append(IntelItem.item_type.in_(item_type))
    if severity:
        filters.append(IntelItem.severity.in_(severity))
    sortable = {"created_at": IntelItem.created_at, "title": func.lower(IntelItem.title),
                "published_at": IntelItem.published_at, "item_type": IntelItem.item_type,
                "severity": IntelItem.severity, "source": IntelItem.source}
    rank = listing.search_rank(page.q, [IntelItem.title, IntelItem.cve_id]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True, pk=IntelItem.id, rank=rank)
    rows = await listing.count_and_page(db, response, select(IntelItem).where(*filters), page,
                                        count_from=IntelItem, filters=filters, order=order)
    items = [r[0] for r in rows]
    total = page.total

    # Linked counts: one grouped query per link table for the whole page
    # (was three COUNT queries per item).
    ids = [item.id for item in items]
    linked: dict[str, int] = {}
    if ids:
        for model in (IntelItemFinding, IntelItemTestCase, IntelItemNote):
            rows = await db.execute(
                select(model.intel_item_id, func.count()).where(model.intel_item_id.in_(ids))
                .group_by(model.intel_item_id)
            )
            for item_id, n in rows.all():
                linked[item_id] = linked.get(item_id, 0) + n
    responses = []
    for item in items:
        resp = IntelItemResponse.model_validate(item)
        resp.linked_count = linked.get(item.id, 0)
        responses.append(resp)

    return listing.page(responses, total)


@router.post("/items", response_model=IntelItemResponse, status_code=status.HTTP_201_CREATED)
async def create_intel_item(
    data: IntelItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a manual intel item."""
    await require_global_permission(Permission.INTEL_CREATE, current_user, db)
    item_data = data.model_dump()
    item_data["published_at"] = to_naive_utc(item_data.get("published_at"))

    item = IntelItem(**item_data, created_by=current_user.id)
    db.add(item)
    await db.commit()
    await _notify_intel_change()
    await db.refresh(item)
    return item


async def _can_view_linked(current_user: User, eng_id: str, perm: Permission, db: AsyncSession) -> bool:
    """Intel items are global but what they link to isn't: a linked finding /
    test case / note is only shown (or unlinkable) for callers who can view
    it in its engagement."""
    return await has_engagement_perm(current_user, eng_id, perm, db)


@router.get("/items/{intel_item_id}", response_model=IntelItemDetailResponse)
async def get_intel_item(
    intel_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single intel item with linked entities."""
    await require_global_permission(Permission.INTEL_VIEW, current_user, db)
    result = await db.execute(
        select(IntelItem)
        .options(
            selectinload(IntelItem.findings),
            selectinload(IntelItem.testcases),
            selectinload(IntelItem.notes),
            selectinload(IntelItem.attachments),
        )
        .where(IntelItem.id == intel_item_id)
    )
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Intel item not found")

    seen: dict = {}

    async def visible(entities, perm: Permission):
        out = []
        for e in entities:
            key = (e.engagement_id, perm)
            if key not in seen:
                seen[key] = await _can_view_linked(current_user, e.engagement_id, perm, db)
            if seen[key]:
                out.append(e)
        return out

    detail = IntelItemDetailResponse.model_validate(item)
    detail.linked_findings = [
        IntelLinkedEntitySummary(id=f.id, title=f.title, type="finding")
        for f in await visible(item.findings, Permission.FINDING_VIEW)
    ]
    detail.linked_testcases = [
        IntelLinkedEntitySummary(id=tc.id, title=tc.title, type="testcase")
        for tc in await visible(item.testcases, Permission.TESTCASE_VIEW)
    ]
    detail.linked_notes = [
        IntelLinkedEntitySummary(id=n.id, title=n.title, type="note")
        for n in await visible(item.notes, Permission.NOTE_VIEW)
    ]
    detail.linked_count = len(detail.linked_findings) + len(detail.linked_testcases) + len(detail.linked_notes)
    detail.attachments = [
        IntelAttachmentResponse.model_validate(att) for att in item.attachments
    ]
    return detail


@router.put("/items/{intel_item_id}", response_model=IntelItemResponse)
async def update_intel_item(
    intel_item_id: str,
    data: IntelItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update an intel item."""
    await require_global_permission(Permission.INTEL_EDIT, current_user, db)
    result = await db.execute(select(IntelItem).where(IntelItem.id == intel_item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Intel item not found")

    update_data = data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(item, field, value)

    await db.commit()
    await _notify_intel_change()
    await db.refresh(item)
    return item


async def _delete_attachment_objects_after_commit(db: AsyncSession, where) -> None:
    """Queue the stored files of the attachments matching ``where`` for
    deletion once the transaction commits. Deleting an item (or a feed's
    items) cascades the attachment rows, which left their objects in
    storage forever."""
    keys = (await db.execute(select(IntelAttachment.filename).where(where))).scalars().all()
    for key in keys:
        storage_tx.delete_after_commit(db, key)


@router.delete("/items/{intel_item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_intel_item(
    intel_item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an intel item."""
    await require_global_permission(Permission.INTEL_DELETE, current_user, db)
    result = await db.execute(select(IntelItem).where(IntelItem.id == intel_item_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Intel item not found")
    await _delete_attachment_objects_after_commit(db, IntelAttachment.intel_item_id == item.id)
    await db.delete(item)
    await db.commit()
    await _notify_intel_change()


# ── Linking ──────────────────────────────────────────────────────

_LINK_LABEL = {"finding": "Finding", "testcase": "Test case", "note": "Note"}


@router.post("/items/{intel_item_id}/links/{entity_type}/{entity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def link_intel_item(
    intel_item_id: str,
    entity_type: Literal["finding", "testcase", "note"],
    entity_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Link an intel item to a finding, testcase, or note."""
    data = IntelLinkRequest(entity_type=entity_type, entity_id=entity_id)
    await require_global_permission(Permission.INTEL_EDIT, current_user, db)
    # Verify item exists
    result = await db.execute(select(IntelItem).where(IntelItem.id == intel_item_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Intel item not found")

    # IntelItem is global (no engagement_id): the record linked must be one
    # the caller may view, as its own GET requires (404 otherwise).
    if not await can_view_record(current_user, db, entity_type, entity_id):
        raise HTTPException(status_code=404, detail=_LINK_LABEL[entity_type] + " not found")

    if data.entity_type == "finding":
        finding = (await db.execute(select(Finding).where(Finding.id == data.entity_id))).scalar_one_or_none()
        if not finding:
            raise HTTPException(status_code=404, detail="Finding not found")
        existing = await db.execute(
            select(IntelItemFinding).where(
                IntelItemFinding.intel_item_id == intel_item_id,
                IntelItemFinding.finding_id == data.entity_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Already linked")
        db.add(IntelItemFinding(intel_item_id=intel_item_id, finding_id=data.entity_id))
    elif data.entity_type == "testcase":
        tc = (await db.execute(select(TestCase).where(TestCase.id == data.entity_id))).scalar_one_or_none()
        if not tc:
            raise HTTPException(status_code=404, detail="Test case not found")
        existing = await db.execute(
            select(IntelItemTestCase).where(
                IntelItemTestCase.intel_item_id == intel_item_id,
                IntelItemTestCase.testcase_id == data.entity_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Already linked")
        db.add(IntelItemTestCase(intel_item_id=intel_item_id, testcase_id=data.entity_id))
    elif data.entity_type == "note":
        note = (await db.execute(select(Note).where(Note.id == data.entity_id))).scalar_one_or_none()
        if not note:
            raise HTTPException(status_code=404, detail="Note not found")
        existing = await db.execute(
            select(IntelItemNote).where(
                IntelItemNote.intel_item_id == intel_item_id,
                IntelItemNote.note_id == data.entity_id,
            )
        )
        if existing.scalar_one_or_none():
            raise HTTPException(status_code=409, detail="Already linked")
        db.add(IntelItemNote(intel_item_id=intel_item_id, note_id=data.entity_id))
    else:
        raise HTTPException(status_code=400, detail="entity_type must be 'finding', 'testcase', or 'note'")

    await db.commit()
    await _notify_intel_change()


@router.delete("/items/{intel_item_id}/links/{entity_type}/{entity_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_intel_item(
    intel_item_id: str,
    entity_type: Literal["finding", "testcase", "note"],
    entity_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unlink an intel item from a finding, testcase, or note."""
    data = IntelLinkRequest(entity_type=entity_type, entity_id=entity_id)
    await require_global_permission(Permission.INTEL_EDIT, current_user, db)
    # Same rule as linking: no stripping links off records you can't see.
    if not await can_view_record(current_user, db, entity_type, entity_id):
        raise HTTPException(status_code=404, detail=_LINK_LABEL[entity_type] + " not found")
    if data.entity_type == "finding":
        result = await db.execute(
            select(IntelItemFinding).where(
                IntelItemFinding.intel_item_id == intel_item_id,
                IntelItemFinding.finding_id == data.entity_id,
            )
        )
        link = result.scalar_one_or_none()
    elif data.entity_type == "testcase":
        result = await db.execute(
            select(IntelItemTestCase).where(
                IntelItemTestCase.intel_item_id == intel_item_id,
                IntelItemTestCase.testcase_id == data.entity_id,
            )
        )
        link = result.scalar_one_or_none()
    elif data.entity_type == "note":
        result = await db.execute(
            select(IntelItemNote).where(
                IntelItemNote.intel_item_id == intel_item_id,
                IntelItemNote.note_id == data.entity_id,
            )
        )
        link = result.scalar_one_or_none()
    else:
        raise HTTPException(status_code=400, detail="entity_type must be 'finding', 'testcase', or 'note'")

    if not link:
        raise HTTPException(status_code=404, detail="Link not found")

    await db.delete(link)
    await db.commit()
    await _notify_intel_change()


@router.get("/by-entity", response_model=List[IntelItemResponse])
async def get_intel_by_entity(
    entity_type: str = Query(..., pattern="^(finding|testcase|note)$"),
    entity_id: str = Query(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get all intel items linked to a specific finding, testcase, or note."""
    await require_global_permission(Permission.INTEL_VIEW, current_user, db)
    # Which items link to a record is that record's data: empty unless the
    # caller can view it.
    from utils.link_visibility import can_view_record
    if not await can_view_record(current_user, db, entity_type, entity_id):
        return []
    if entity_type == "finding":
        query = (
            select(IntelItem)
            .join(IntelItemFinding, IntelItemFinding.intel_item_id == IntelItem.id)
            .where(IntelItemFinding.finding_id == entity_id)
        )
    elif entity_type == "testcase":
        query = (
            select(IntelItem)
            .join(IntelItemTestCase, IntelItemTestCase.intel_item_id == IntelItem.id)
            .where(IntelItemTestCase.testcase_id == entity_id)
        )
    else:
        query = (
            select(IntelItem)
            .join(IntelItemNote, IntelItemNote.intel_item_id == IntelItem.id)
            .where(IntelItemNote.note_id == entity_id)
        )

    result = await db.execute(query.order_by(IntelItem.created_at.desc()))
    items = result.scalars().all()
    return [IntelItemResponse.model_validate(item) for item in items]


# ── Attachments ──────────────────────────────────────────────────

@router.post("/items/{intel_item_id}/attachments", response_model=List[IntelAttachmentResponse], status_code=status.HTTP_201_CREATED)
async def upload_intel_attachments(
    intel_item_id: str,
    files: List[UploadFile] = FastAPIFile(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload one or more file attachments to an intel item."""
    await require_global_permission(Permission.INTEL_EDIT, current_user, db)

    # Verify item exists
    result = await db.execute(select(IntelItem).where(IntelItem.id == intel_item_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Intel item not found")

    import uuid as _uuid
    created = []
    for file in files:
        content = await read_upload_capped(
            file, MAX_INTEL_ATTACHMENT_BYTES,
            detail=f"Intel attachment exceeds the {MAX_INTEL_ATTACHMENT_BYTES}-byte size limit.",
        )
        # The key never carries the uploader's filename (path separators,
        # quotes, control characters); it lives in original_filename.
        ext = os.path.splitext(file.filename or "")[1]
        ext = ext if re.fullmatch(r"\.[A-Za-z0-9]{1,10}", ext) else ""
        storage_key = f"intel/{intel_item_id}/{_uuid.uuid4()}{ext}"
        content_type = file.content_type or "application/octet-stream"

        await storage_tx.upload(db, content, storage_key, content_type)

        attachment = IntelAttachment(
            intel_item_id=intel_item_id,
            filename=storage_key,
            original_filename=sanitize_original_filename(file.filename),
            file_size=len(content),
            mime_type=content_type,
            created_by=current_user.id,
        )
        db.add(attachment)
        created.append(attachment)

    await db.commit()
    await _notify_intel_change()
    for att in created:
        await db.refresh(att)

    return created


@router.get("/items/{intel_item_id}/attachments/{attachment_id}/download", response_class=StreamingResponse,
            responses={200: {"content": {"application/octet-stream": {}}, "description": "The file (its own MIME type)"}})
async def download_intel_attachment(
    intel_item_id: str,
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download an intel attachment, streamed through the backend (the object
    store is never reachable from the browser)."""
    await require_global_permission(Permission.INTEL_VIEW, current_user, db)

    result = await db.execute(
        select(IntelAttachment).where(
            IntelAttachment.id == attachment_id,
            IntelAttachment.intel_item_id == intel_item_id,
        )
    )
    attachment = result.scalar_one_or_none()
    if not attachment:
        raise HTTPException(status_code=404, detail="Attachment not found")

    try:
        stream = await storage_service.get_file_stream(attachment.filename)
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
            raise HTTPException(status_code=404, detail="File not found in storage")
        logger.warning("intel attachment %s: storage read failed: %s", attachment.id, e)
        raise HTTPException(status_code=500, detail="Failed to download file")
    return StreamingResponse(
        stream,
        media_type=attachment.mime_type or "application/octet-stream",
        headers={"Content-Disposition": content_disposition_attachment(attachment.original_filename)},
    )


@router.delete("/items/{intel_item_id}/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_intel_attachment(
    intel_item_id: str,
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an intel attachment."""
    await require_global_permission(Permission.INTEL_EDIT, current_user, db)

    result = await db.execute(
        select(IntelAttachment).where(
            IntelAttachment.id == attachment_id,
            IntelAttachment.intel_item_id == intel_item_id,
        )
    )
    attachment = result.scalar_one_or_none()
    if not attachment:
        raise HTTPException(status_code=404, detail="Attachment not found")

    storage_tx.delete_after_commit(db, attachment.filename)  # once the row is gone
    await db.delete(attachment)
    await db.commit()
    await _notify_intel_change()


# ── Intel Feeds ──────────────────────────────────────────────────

@router.get("/feeds", response_model=List[IntelFeedResponse])
async def list_feeds(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all configured feeds."""
    await require_global_permission(Permission.INTEL_VIEW, current_user, db)
    result = await db.execute(select(IntelFeed).order_by(IntelFeed.name))
    return result.scalars().all()


@router.post("/feeds", response_model=IntelFeedResponse, status_code=status.HTTP_201_CREATED)
async def create_feed(
    data: IntelFeedCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Add a new RSS/Atom feed."""
    await require_global_permission(Permission.INTEL_MANAGE_FEEDS, current_user, db)

    feed = IntelFeed(**data.model_dump(), created_by=current_user.id)
    db.add(feed)
    await db.commit()
    await _notify_intel_change()
    await db.refresh(feed)
    return feed


@router.put("/feeds/{feed_id}", response_model=IntelFeedResponse)
async def update_feed(
    feed_id: str,
    data: IntelFeedUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update a feed."""
    await require_global_permission(Permission.INTEL_MANAGE_FEEDS, current_user, db)

    result = await db.execute(select(IntelFeed).where(IntelFeed.id == feed_id))
    feed = result.scalar_one_or_none()
    if not feed:
        raise HTTPException(status_code=404, detail="Feed not found")

    from utils.partial_update import sent_fields
    for field, value in sent_fields(data, required=("name", "url", "feed_type", "enabled", "verify_tls")).items():
        setattr(feed, field, value)
    await db.commit()
    await _notify_intel_change()
    await db.refresh(feed)
    return feed


@router.delete("/feeds/{feed_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_feed(
    feed_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a feed and its items."""
    await require_global_permission(Permission.INTEL_MANAGE_FEEDS, current_user, db)

    result = await db.execute(select(IntelFeed).where(IntelFeed.id == feed_id))
    feed = result.scalar_one_or_none()
    if not feed:
        raise HTTPException(status_code=404, detail="Feed not found")
    await _delete_attachment_objects_after_commit(
        db, IntelAttachment.intel_item_id.in_(select(IntelItem.id).where(IntelItem.feed_id == feed.id)))
    await db.delete(feed)
    await db.commit()
    await _notify_intel_change()


# ── Feed Refresh (RSS fetching) ──────────────────────────────────

@router.post("/feeds/refresh", response_model=FeedRefresh)
async def refresh_feeds(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch all enabled feeds and import new items."""
    await require_global_permission(Permission.INTEL_MANAGE_FEEDS, current_user, db)
    from utils.intel_refresh import refresh_enabled_feeds
    total_new, processed = await refresh_enabled_feeds(db)
    if total_new:
        await _notify_intel_change()
    return {"new_items": total_new, "feeds_processed": processed}
