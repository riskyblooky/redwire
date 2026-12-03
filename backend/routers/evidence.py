import asyncio
import os
import uuid
from fastapi import APIRouter, Depends, HTTPException, status, Form, Query, UploadFile, File as FastAPIFile
from sqlalchemy.ext.asyncio import AsyncSession
from utils.uploads import content_disposition_attachment, read_upload_capped, safe_content_type, MAX_EVIDENCE_BYTES
from sqlalchemy import select
from typing import List, Optional
import logging
from database import get_db
from models.evidence import Evidence
from models.user import User, UserRole
from schemas.evidence import EvidenceResponse, EvidenceUpdate
from auth.dependencies import get_current_user
from auth.rbac import owned_perm, require_engagement_perm, role_bypasses
from models.permission import Permission
from utils.storage import storage_service
from utils.collaboration import create_activity_log

from models.finding import Finding
from utils import status_roles
from models.testcase import TestCase
from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS
import io
from utils import storage_tx

logger = logging.getLogger(__name__)

from fastapi.responses import StreamingResponse
from schemas.evidence import DownloadToken, ExifData, ExifStripped
from schemas.finding import PresignedUrl

router = APIRouter(prefix="/evidence", tags=["evidence"])

async def get_evidence_engagement_id(evidence: Evidence, db: AsyncSession) -> Optional[str]:
    """Resolve the engagement ID for an evidence item, checking direct, finding, and testcase links."""
    if evidence.engagement_id:
        return evidence.engagement_id
    if evidence.finding_id:
        result = await db.execute(select(Finding.engagement_id).where(Finding.id == evidence.finding_id))
        return result.scalar_one_or_none()
    if evidence.testcase_id:
        result = await db.execute(select(TestCase.engagement_id).where(TestCase.id == evidence.testcase_id))
        return result.scalar_one_or_none()
    return None


# GHSA-287x-h6p3-frfv follow-up: keys of `update_data` that drive report
# rendering and therefore inherit the byte-level chain-of-custody guard.
# Touching any of these on evidence whose parent finding is evidence-locked
# silently changes what the next report regeneration emits as proof for
# the finding — same chain-of-custody class as a byte mutation, just a
# different sink. `description` is intentionally *not* in this set: it's
# an annotation, not load-bearing on the verification, and locking it
# would block legitimate post-VERIFY commentary.
EVIDENCE_COC_LOCKED_FIELDS = frozenset({
    "include_in_report",
    "classification_level",
    "classification_suffix",
})


async def _assert_evidence_mutable(
    db: AsyncSession, evidence: Evidence, current_user: User, action: str
) -> None:
    """Chain-of-custody guard: evidence on an evidence-locked finding
    (status role ``evidence_locked``) is immutable.

    Applies to byte-level mutations (delete / replace-file / strip-exif) and binds
    every caller including admins, since the integrity property belongs to the
    data, not the actor.
    """
    if not evidence.finding_id:
        return
    result = await db.execute(
        select(Finding.status).where(Finding.id == evidence.finding_id)
    )
    current = result.scalar_one_or_none()
    statuses = await status_roles.finding_statuses(db)
    if current in statuses.evidence_locked:
        logger.warning(
            "Blocked %s on evidence %s by user %s: parent finding %s is %s (evidence locked)",
            action, evidence.id, current_user.id, evidence.finding_id, current,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Evidence is locked: parent finding is {statuses.label(current)}",
        )

async def assert_finding_accepts_evidence(
    db: AsyncSession, finding_id: str, current_user: User, action: str
) -> None:
    """New evidence can't be attached to an evidence-locked finding — the same
    chain-of-custody property as _assert_evidence_mutable, from the other
    side: what was verified is what the report proves."""
    result = await db.execute(select(Finding.status).where(Finding.id == finding_id))
    current = result.scalar_one_or_none()
    statuses = await status_roles.finding_statuses(db)
    if current in statuses.evidence_locked:
        logger.warning(
            "Blocked %s into evidence-locked finding %s (%s) by user %s", action, finding_id, current, current_user.id,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Finding is {statuses.label(current)}: evidence is locked. Move it to another status to add evidence.",
        )


async def _require_evidence_perm(db, evidence, user, own_permission, any_permission=None, *, action):
    """Evidence's permission check, via the shared rbac helpers: the
    engagement is resolved from the evidence (or its finding / test case);
    with ``any_permission`` it's the owner-vs-ANY check on created_by.
    Evidence with no engagement is reachable only by the bypass roles."""
    perm = owned_perm(user, evidence.created_by, own_permission, any_permission) if any_permission else own_permission
    if role_bypasses(user, perm):
        return
    await require_engagement_perm(user, await get_evidence_engagement_id(evidence, db), perm, db, action=action)


@router.get("/{evidence_id}", response_model=EvidenceResponse)
async def get_evidence(
    evidence_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get evidence metadata."""
    from models.finding import Finding
    from models.testcase import TestCase
    
    result = await db.execute(
        select(Evidence, User.username, User.full_name, Finding.title.label("finding_title"), Finding.status.label("finding_status"), TestCase.title.label("testcase_title"))
        .outerjoin(User, Evidence.created_by == User.id)
        .outerjoin(Finding, Evidence.finding_id == Finding.id)
        .outerjoin(TestCase, Evidence.testcase_id == TestCase.id)
        .where(Evidence.id == evidence_id)
    )
    row = result.first()

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidence not found"
        )

    evidence, username, full_name, finding_title, finding_status, testcase_title = row
    
    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_VIEW, action="view evidence")
    
    evidence.created_by_username = username
    evidence.created_by_full_name = full_name
    evidence.finding_title = finding_title
    evidence.finding_status = getattr(finding_status, "value", finding_status)
    evidence.testcase_title = testcase_title

    return evidence

@router.put("/{evidence_id}", response_model=EvidenceResponse)
async def update_evidence(
    evidence_id: str,
    payload: EvidenceUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Update evidence metadata."""
    update_data = payload.model_dump(exclude_unset=True)
    if update_data.get("include_in_report", False) is None:
        del update_data["include_in_report"]  # not nullable in meaning: null = leave as is
    result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
    evidence = result.scalar_one_or_none()
    
    if not evidence:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidence not found"
        )
    
    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_EDIT,
                                 Permission.EVIDENCE_EDIT_ANY, action="modify this evidence")
    
    # GHSA-287x-h6p3-frfv follow-up: extend the chain-of-custody guard to
    # the metadata flags that drive report rendering. See
    # EVIDENCE_COC_LOCKED_FIELDS at the top of this module for the list.
    if EVIDENCE_COC_LOCKED_FIELDS.intersection(update_data):
        await _assert_evidence_mutable(db, evidence, current_user, "metadata-edit")

    # Change summary: parts are collected as each field is applied, and the
    # message is assembled after the last one (it used to be built here,
    # before the classification / link parts were added, so those never
    # appeared in the activity log).
    change_parts = []
    if "description" in update_data:
        change_parts.append("description")
    if "include_in_report" in update_data:
        old_include = getattr(evidence, "include_in_report", None)
        change_parts.append(f"include in report: {str(old_include).lower()} → {str(update_data['include_in_report']).lower()}")

    if "description" in update_data:
        evidence.description = update_data["description"]
    if "include_in_report" in update_data:
        evidence.include_in_report = update_data["include_in_report"]
    # Portion-marking overrides (null clears → inherit the finding/engagement default).
    if "classification_level" in update_data:
        val = update_data["classification_level"]
        evidence.classification_level = (str(val)[:20] if val else None)
        change_parts.append("classification")
    if "classification_suffix" in update_data:
        val = update_data["classification_suffix"]
        evidence.classification_suffix = (str(val)[:120] if val else None)

    # Re-linking: an attachment belongs to at most one finding OR one test
    # case. The client sends the intended end state; a null clears the link.
    if "finding_id" in update_data or "testcase_id" in update_data:
        # Moving/removing evidence tied to an evidence-locked finding is a
        # chain-of-custody change — block it like a byte mutation.
        await _assert_evidence_mutable(db, evidence, current_user, "relink")

        new_finding_id = (update_data.get("finding_id") if "finding_id" in update_data else evidence.finding_id) or None
        new_testcase_id = (update_data.get("testcase_id") if "testcase_id" in update_data else evidence.testcase_id) or None
        if new_finding_id and new_testcase_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Evidence can be linked to a finding or a test case, not both.",
            )

        eng_id = await get_evidence_engagement_id(evidence, db)
        if new_finding_id:
            res = await db.execute(select(Finding.engagement_id).where(Finding.id == new_finding_id))
            target_eng = res.scalar_one_or_none()
            if target_eng is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found")
            if eng_id and target_eng != eng_id:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Finding belongs to a different engagement.")
            evidence.engagement_id = evidence.engagement_id or target_eng
            if new_finding_id != evidence.finding_id:
                # Linking INTO a verified finding changes its proof too.
                await assert_finding_accepts_evidence(db, new_finding_id, current_user, "relink")
        if new_testcase_id:
            res = await db.execute(select(TestCase.engagement_id).where(TestCase.id == new_testcase_id))
            target_eng = res.scalar_one_or_none()
            if target_eng is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Test case not found")
            if eng_id and target_eng != eng_id:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Test case belongs to a different engagement.")
            evidence.engagement_id = evidence.engagement_id or target_eng

        evidence.finding_id = new_finding_id
        evidence.testcase_id = new_testcase_id
        change_parts.append("link")

    evidence.updated_by = current_user.id
    change_details = f"Updated evidence '{evidence.original_filename}'"
    if change_parts:
        change_details += f" — {', '.join(change_parts)}"
    
    await db.commit()
    
    # Reload with username
    result = await db.execute(
        select(Evidence, User.username, User.full_name)
        .outerjoin(User, Evidence.created_by == User.id)
        .where(Evidence.id == evidence.id)
    )
    row = result.first()
    if row:
        evidence, username, full_name = row
        evidence.created_by_username = username
        evidence.created_by_full_name = full_name
    else:
        await db.refresh(evidence)

    # Log activity
    await create_activity_log(
        db,
        engagement_id=evidence.engagement_id,  # may be None: logged without an engagement
        user_id=current_user.id,
        action="updated_evidence",
        resource_type="evidence",
        resource_id=evidence.id,
        resource_name=evidence.original_filename,
        details=change_details
    )

    
    return evidence

@router.delete("/{evidence_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_evidence(
    evidence_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Delete evidence."""
    result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
    evidence = result.scalar_one_or_none()
    
    if not evidence:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidence not found"
        )
    
    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_DELETE,
                                 Permission.EVIDENCE_DELETE_ANY, action="delete this evidence")

    await _assert_evidence_mutable(db, evidence, current_user, "delete")

    # Capture details before deletion
    engagement_id = evidence.engagement_id
    evidence_id = evidence.id
    filename = evidence.filename
    original_filename = evidence.original_filename

    # The object goes once the row's delete has committed: deleting it first
    # left a row pointing at nothing whenever the DB delete then failed.
    storage_tx.delete_after_commit(db, filename)
        
    # Delete from database
    from utils.thread_cleanup import sweep_threads
    await sweep_threads(db, "evidence", evidence.id)
    await db.delete(evidence)
    await db.commit()
    
    # Log activity
    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=current_user.id,
        action="deleted_evidence",
        resource_type="evidence",
        resource_id=evidence_id,
        resource_name=original_filename,
        details=f"Deleted evidence {original_filename}"
    )

    
    return None

async def _swap_evidence_object(db: AsyncSession, evidence: Evidence, body: bytes, content_type: str) -> None:
    """Point ``evidence`` at a new object holding ``body``. The new object
    is tied to the transaction and the old one is deleted only after the
    commit, so a failed save keeps the original file and leaves no orphan.
    (Overwriting the key in place changed the file even when the save
    failed.)"""
    old_key = evidence.filename
    new_key = f"{uuid.uuid4()}{os.path.splitext(old_key or '')[1]}"
    await storage_tx.upload(db, body, new_key, content_type)
    storage_tx.delete_after_commit(db, old_key)
    if evidence.file_path and evidence.file_path != old_key:
        storage_tx.delete_after_commit(db, evidence.file_path)
    evidence.filename = new_key
    evidence.file_path = new_key


@router.put("/{evidence_id}/replace-file", response_model=EvidenceResponse)
async def replace_evidence_file(
    evidence_id: str,
    file: UploadFile = FastAPIFile(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Replace the file content of an existing evidence item (e.g. after image editing)."""
    result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
    evidence = result.scalar_one_or_none()

    if not evidence:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidence not found"
        )

    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_EDIT,
                                 Permission.EVIDENCE_EDIT_ANY, action="modify this evidence")

    await _assert_evidence_mutable(db, evidence, current_user, "replace-file")

    # Read file content and overwrite in storage using the same key
    # Same rules as the original upload: size-capped, and the type comes
    # from the stored file's extension, never the client's Content-Type
    # (which could flip an image into inline-rendered HTML).
    file_content = await read_upload_capped(
        file, MAX_EVIDENCE_BYTES,
        detail=f"Evidence upload exceeds the {MAX_EVIDENCE_BYTES}-byte size limit.",
    )
    content_type = safe_content_type(evidence.filename)

    await _swap_evidence_object(db, evidence, file_content, content_type)

    # Update metadata in DB
    evidence.file_size = len(file_content)
    evidence.mime_type = content_type
    evidence.updated_by = current_user.id

    await db.commit()

    # Reload with username
    result = await db.execute(
        select(Evidence, User.username, User.full_name)
        .outerjoin(User, Evidence.created_by == User.id)
        .where(Evidence.id == evidence.id)
    )
    row = result.first()
    if row:
        evidence, username, full_name = row
        evidence.created_by_username = username
        evidence.created_by_full_name = full_name
    else:
        await db.refresh(evidence)

    # Log activity
    await create_activity_log(
        db,
        engagement_id=evidence.engagement_id,
        user_id=current_user.id,
        action="edited_evidence_image",
        resource_type="evidence",
        resource_id=evidence.id,
        resource_name=evidence.original_filename,
        details=f"Replaced file content for {evidence.original_filename} (image edit)"
    )

    return evidence

@router.get("/{evidence_id}/url", response_model=PresignedUrl)
async def get_evidence_presigned_url(
    evidence_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Generate a presigned URL for an evidence file (generic)."""
    result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
    evidence = result.scalar_one_or_none()
    
    if not evidence:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidence not found"
        )
    
    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_VIEW, action="access this file")
            
    url = storage_service.get_presigned_url(evidence.filename)
    return {"url": url}

# Query-param authentication for the download endpoint. The frontend
# attaches the JWT to ?token=... because <img src> and window.open
# can't carry an Authorization header — and that puts the credential
# into URL sinks (browser history, proxy logs, Referer).
#
# To make those sinks low-value, the dependency now ONLY accepts a
# purpose-scoped, short-lived JWT minted by POST /evidence/{id}/
# download-token: type == "evidence_dl", an "eid" claim that pins it
# to a specific evidence row, and a 60-second lifetime. A captured
# download URL therefore can't be replayed against any other endpoint
# or against a different evidence row. GHSA-gjcp-hxgm-2vx7.
async def get_current_user_from_token(
    evidence_id: str,
    token: str = Query(...),
    db: AsyncSession = Depends(get_db)
) -> User:
    from auth.jwt import decode_token, is_token_blacklisted

    # Check blacklist/revocation first (sync Redis: off the event loop)
    if await asyncio.to_thread(is_token_blacklisted, token):
        raise HTTPException(status_code=401, detail="Token has been revoked")

    payload = decode_token(token)
    if not payload or payload.get("type") != "evidence_dl":
        raise HTTPException(status_code=401, detail="Invalid token")

    if payload.get("eid") != evidence_id:
        raise HTTPException(status_code=401, detail="Token not issued for this evidence")

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")

    return user

@router.post("/{evidence_id}/download-token", response_model=DownloadToken)
async def create_evidence_download_token(
    evidence_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mint a short-lived (60s) download-only JWT for this evidence id.

    Header-authenticated so the long-lived session token never leaves the
    Authorization header. The returned JWT has type=evidence_dl and is
    scoped to this evidence_id via the eid claim — get_current_user_from_token
    on /download rejects anything else. GHSA-gjcp-hxgm-2vx7.
    """
    from datetime import timedelta
    from auth.jwt import create_access_token

    result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
    evidence = result.scalar_one_or_none()
    if not evidence:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidence not found",
        )

    # Mirror the same authorization the download route enforces — issuing
    # a token to a caller who can't use the underlying file would be a
    # capability leak. A read, so READ_ONLY_ADMIN is in (as on /download).
    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_VIEW,
                                 action="download files from this engagement")

    dl_token = create_access_token(
        data={
            "sub": current_user.id,
            "type": "evidence_dl",
            "eid": evidence_id,
        },
        expires_delta=timedelta(seconds=60),
    )
    return {"token": dl_token}


@router.get("/{evidence_id}/download", response_class=StreamingResponse,
            responses={200: {"content": {"application/octet-stream": {}}, "description": "The file (its own MIME type)"}})
async def download_evidence(
    evidence_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user_from_token)
):
    """Download evidence file directly via backend proxy."""
    from fastapi.responses import StreamingResponse
    
    result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
    evidence = result.scalar_one_or_none()
    
    if not evidence:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evidence not found"
        )
    
    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_VIEW, action="download files from this engagement")
    
    try:
        file_stream = await storage_service.get_file_stream(evidence.filename)
        
        return StreamingResponse(
            file_stream, 
            media_type=evidence.mime_type or "application/octet-stream",
            headers={"Content-Disposition": content_disposition_attachment(evidence.original_filename)}
        )
    except Exception as e:
        # Check for MinIO/S3 missing file error
        error_str = str(e)
        if "NoSuchKey" in error_str or "404" in error_str:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="File not found in storage. It may have been deleted or moved."
            )
            
        logger.warning(f"Download error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to download file"
        )


# ─── EXIF helpers ────────────────────────────────────────────────────

def _extract_exif_dict(image_bytes: bytes) -> dict:
    """Extract EXIF data from image bytes, returning a JSON-safe dict."""
    try:
        img = Image.open(io.BytesIO(image_bytes))
        exif_data = img._getexif()  # type: ignore
        if not exif_data:
            return {}
        result = {}
        for tag_id, value in exif_data.items():
            tag_name = TAGS.get(tag_id, str(tag_id))
            # Skip binary/thumbnail data
            if isinstance(value, bytes):
                continue
            # Handle IFDRational and other non-serializable types
            try:
                if hasattr(value, 'numerator'):
                    value = float(value)
                elif isinstance(value, tuple):
                    value = [float(v) if hasattr(v, 'numerator') else v for v in value]
                # Verify it's JSON-serializable
                import json
                json.dumps(value)
                result[tag_name] = value
            except (TypeError, ValueError, OverflowError):
                result[tag_name] = str(value)
        return result
    except Exception:
        logger.debug("EXIF read failed", exc_info=True)
        return {}


@router.get("/{evidence_id}/exif", response_model=ExifData)
async def get_evidence_exif(
    evidence_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Extract and return EXIF metadata from an image evidence file."""
    result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
    evidence = result.scalar_one_or_none()

    if not evidence:
        raise HTTPException(status_code=404, detail="Evidence not found")

    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_VIEW, action="access this file")

    # Only process images
    if not evidence.mime_type or not evidence.mime_type.startswith('image/'):
        return {"exif": {}, "has_exif": False}

    try:
        image_bytes = await storage_service.download_file(evidence.filename)
    except Exception:
        logger.exception("Failed to read evidence %s from storage", evidence.id)
        raise HTTPException(status_code=500, detail="Failed to read file")

    exif = await asyncio.to_thread(_extract_exif_dict, image_bytes)  # PIL decode: off the loop
    return {"exif": exif, "has_exif": len(exif) > 0}


# EXIF tags strip-exif keeps: when the shot was taken (the documented
# behaviour) and Orientation (without it a phone photo displays sideways).
_EXIF_KEEP_IFD0 = (0x0112,)            # Orientation
_EXIF_KEEP_EXIFIFD = (0x9003, 0x9004)  # DateTimeOriginal, DateTimeDigitized


def _strip_exif_bytes(image_bytes: bytes) -> bytes:
    """Re-save the image with only the kept EXIF tags.

    JPEGs keep their quantisation tables and subsampling (a plain save
    re-encoded at quality 75), every frame of an animated image is kept,
    and so is the ICC colour profile."""
    from PIL import ExifTags
    img = Image.open(io.BytesIO(image_bytes))
    fmt = img.format or "JPEG"
    old = img.getexif()
    new = Image.Exif()
    for tag in _EXIF_KEEP_IFD0:
        if tag in old:
            new[tag] = old[tag]
    old_ifd = old.get_ifd(ExifTags.IFD.Exif)
    kept = {t: old_ifd[t] for t in _EXIF_KEEP_EXIFIFD if t in old_ifd}
    if kept:
        new.get_ifd(ExifTags.IFD.Exif).update(kept)

    opts: dict = {"format": fmt}
    if fmt in ("JPEG", "PNG", "WEBP", "TIFF"):
        opts["exif"] = new.tobytes()
    if img.info.get("icc_profile"):
        opts["icc_profile"] = img.info["icc_profile"]
    if fmt == "JPEG":
        opts.update(quality="keep", subsampling="keep")
    elif fmt == "WEBP":
        opts["lossless"] = bool(img.info.get("lossless"))
        if not opts["lossless"]:
            opts["quality"] = 95
    if getattr(img, "n_frames", 1) > 1 and fmt in ("GIF", "PNG", "WEBP", "TIFF"):
        opts["save_all"] = True
        for k in ("duration", "loop", "disposal", "transparency", "background"):
            if k in img.info:
                opts[k] = img.info[k]
    out = io.BytesIO()
    img.save(out, **opts)
    return out.getvalue()


@router.post("/{evidence_id}/strip-exif", response_model=ExifStripped)
async def strip_evidence_exif(
    evidence_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Strip all EXIF data from an image except DateTimeOriginal,
    DateTimeDigitized and Orientation (see _strip_exif_bytes)."""
    result = await db.execute(select(Evidence).where(Evidence.id == evidence_id))
    evidence = result.scalar_one_or_none()

    if not evidence:
        raise HTTPException(status_code=404, detail="Evidence not found")

    await _require_evidence_perm(db, evidence, current_user, Permission.EVIDENCE_EDIT,
                                 Permission.EVIDENCE_EDIT_ANY, action="modify this evidence")

    await _assert_evidence_mutable(db, evidence, current_user, "strip-exif")

    if not evidence.mime_type or not evidence.mime_type.startswith('image/'):
        raise HTTPException(status_code=400, detail="Not an image file")

    # Download file from storage
    try:
        image_bytes = await storage_service.download_file(evidence.filename)
    except Exception:
        logger.exception("Failed to read evidence %s from storage", evidence.id)
        raise HTTPException(status_code=500, detail="Failed to read file")

    # Extract EXIF before stripping
    old_exif = await asyncio.to_thread(_extract_exif_dict, image_bytes)  # PIL: off the loop
    date_taken = old_exif.get('DateTimeOriginal') or old_exif.get('DateTimeDigitized') or old_exif.get('DateTime')

    try:
        clean_bytes = await asyncio.to_thread(_strip_exif_bytes, image_bytes)
    except Exception:
        logger.exception("Failed to strip EXIF from evidence %s", evidence.id)
        raise HTTPException(status_code=400, detail="Could not process this image")

    # Re-upload the clean image
    content_type = evidence.mime_type or "application/octet-stream"
    await _swap_evidence_object(db, evidence, clean_bytes, content_type)

    # Update file size in DB
    evidence.file_size = len(clean_bytes)
    evidence.updated_by = current_user.id
    await db.commit()

    # Log activity
    await create_activity_log(
        db,
        engagement_id=evidence.engagement_id,
        user_id=current_user.id,
        action="stripped_exif",
        resource_type="evidence",
        resource_id=evidence.id,
        resource_name=evidence.original_filename,
        details=f"Stripped EXIF metadata from {evidence.original_filename}"
    )

    stripped_count = len(old_exif)
    return {
        "message": f"Stripped {stripped_count} EXIF tags",
        "date_taken": date_taken,
        "new_file_size": len(clean_bytes),
    }
