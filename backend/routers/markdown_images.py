"""Inline markdown image storage.

Two endpoints — upload and fetch — both auth-required and scoped by
engagement. The frontend's tiptap editor calls POST on paste/drop, then
embeds the image as a `/api/markdown-images/{id}` URL.

Permission model: uploading to an engagement needs a write permission there
(any non-view one; admins and team leads always pass). Fetching the image bytes
re-checks engagement view permission, so a user removed from an
engagement loses access to its markdown images.

Library scope (``scope=library``, no engagement): images pasted into
shared editors that have no engagement — finding / test-case /
report-layout templates and intel items. Any authenticated user may
upload (rate-limited) and fetch them: the same audience that can read
those templates, which copy the image URLs into engagement findings.
"""

import uuid
import os
from io import BytesIO

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from utils.uploads import read_upload_capped
from models.user import User
from models.markdown_image import MarkdownImage
from models.engagement import Engagement
from models.permission import Permission
from auth.dependencies import get_current_user
from auth.rbac import has_engagement_perm
from utils import storage_tx
from utils.storage import storage_service
from utils.uploads import sanitize_original_filename
from rate_limit import limiter



from schemas.markdown_image import (
    MarkdownImageResponse,
)


router = APIRouter(prefix="/markdown-images", tags=["markdown-images"])


_ALLOWED_TYPES = {
    "image/png", "image/jpeg", "image/gif", "image/webp",
    "image/bmp",
}
_MAX_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
_EXT_FALLBACK = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
}


async def _check_engagement_view(user: User, engagement_id: str, db: AsyncSession) -> None:
    """Raise 403 unless user has view access to the engagement."""
    if not await has_engagement_perm(user, engagement_id, Permission.ENGAGEMENT_VIEW, db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to access this engagement",
        )


async def _check_engagement_write(user: User, engagement_id: str, db: AsyncSession) -> None:
    """Uploading is a write: the caller must hold some non-view permission
    on the engagement (images are pasted into findings, test cases, notes,
    discussions … each with its own create/edit permission). View-only
    members — and read-only admins without a grant — can still fetch."""
    from auth.rbac import engagement_permissions, is_read_permission
    perms = await engagement_permissions(user, engagement_id, db)
    if not any(not is_read_permission(p) for p in perms):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You don't have permission to edit content in this engagement",
        )


@router.post("", status_code=status.HTTP_201_CREATED, response_model=MarkdownImageResponse)
@limiter.limit("60/minute")
async def upload_markdown_image(
    request: Request,
    file: UploadFile = File(...),
    engagement_id: Optional[str] = Form(None, max_length=64),
    scope: str = Form("engagement", max_length=20),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload an image embedded inline in a markdown editor."""
    if scope not in ("engagement", "library"):
        raise HTTPException(status_code=400, detail="scope must be 'engagement' or 'library'")
    if scope == "library":
        if engagement_id:
            raise HTTPException(status_code=400, detail="Library images can't belong to an engagement")
    else:
        if not engagement_id:
            raise HTTPException(status_code=400, detail="engagement_id is required for engagement images")
        # Verify engagement exists and caller has view access
        eng_result = await db.execute(select(Engagement).where(Engagement.id == engagement_id))
        if eng_result.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Engagement not found")
        await _check_engagement_write(current_user, engagement_id, db)

    content_type = (file.content_type or "").lower()
    if content_type not in _ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported image type: {content_type or 'unknown'}")

    # Capped read: stops at the limit instead of buffering the whole upload.
    body = await read_upload_capped(file, _MAX_SIZE_BYTES,
                                    detail=f"Image exceeds {_MAX_SIZE_BYTES // (1024 * 1024)} MB limit")
    if len(body) == 0:
        raise HTTPException(status_code=400, detail="Empty file")

    image_id = str(uuid.uuid4())
    ext = _EXT_FALLBACK.get(content_type, "")
    if not ext and file.filename and "." in file.filename:
        ext = "." + file.filename.rsplit(".", 1)[-1].lower()
    storage_key = f"markdown/{engagement_id if scope == 'engagement' else 'library'}/{image_id}{ext}"

    await storage_tx.upload(db, body, storage_key, content_type)

    row = MarkdownImage(
        id=image_id,
        storage_key=storage_key,
        scope=scope,
        engagement_id=engagement_id if scope == "engagement" else None,
        created_by=current_user.id,
        content_type=content_type,
        size_bytes=len(body),
        original_filename=sanitize_original_filename(file.filename),
    )
    db.add(row)
    await db.commit()

    return {
        "id": image_id,
        "url": f"/api/markdown-images/{image_id}",
        "content_type": content_type,
        "size_bytes": len(body),
    }


@router.get("/{image_id}", response_class=StreamingResponse,
            responses={200: {"content": {"image/*": {}}, "description": "The image"}})
async def get_markdown_image(
    image_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Stream an inline markdown image. Re-checks engagement permission."""
    result = await db.execute(select(MarkdownImage).where(MarkdownImage.id == image_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Image not found")

    if row.scope != "library":
        await _check_engagement_view(current_user, row.engagement_id, db)

    body = await storage_service.download_file(row.storage_key)
    return StreamingResponse(
        BytesIO(body),
        media_type=row.content_type,
        headers={
            "Cache-Control": "private, max-age=3600",
            "Content-Length": str(len(body)),
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )
