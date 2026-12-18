"""Storing an uploaded evidence file: the one pipeline behind the
engagement, finding and test-case upload endpoints (which used to carry
three drifting copies). Callers do their own permission checks and
activity log; this reads the upload under the size cap, stores it under a
server-chosen key with a server-derived MIME type, and inserts the row.
"""
import logging
from typing import Optional

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from models.evidence import Evidence
from utils.uploads import MAX_EVIDENCE_BYTES, read_upload_capped, store_upload

logger = logging.getLogger(__name__)


async def store_evidence(
    db: AsyncSession,
    file: UploadFile,
    *,
    engagement_id: str,
    uploader,
    description: Optional[str],
    include_in_report: bool,
    finding_id: Optional[str] = None,
    testcase_id: Optional[str] = None,
    commit: bool = True,
) -> Evidence:
    """Store ``file`` as evidence and commit the row (``commit=False``:
    flush it, for a caller adding more rows in the same transaction).
    Returns it with the uploader's name filled in for the response."""
    content = await read_upload_capped(
        file, MAX_EVIDENCE_BYTES,
        detail=f"Evidence upload exceeds the {MAX_EVIDENCE_BYTES}-byte size limit.",
    )
    # GHSA-h77m-pjqc-5cm3 follow-up: the MIME type comes from the filename,
    # not the client's Content-Type header (store_upload); the frontend reads
    # Evidence.mime_type to decide whether to preview inline.
    try:
        stored = await store_upload(db, content, file.filename, fallback_name="unknown")
    except Exception:
        # Logged, not echoed: the storage error can name internal hosts.
        logger.exception("Evidence upload to storage failed")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail="Couldn't store the file. Please retry.")

    evidence = Evidence(
        engagement_id=engagement_id,
        finding_id=finding_id,
        testcase_id=testcase_id,
        filename=stored.key,
        original_filename=stored.original_filename,
        file_path=stored.key,
        file_size=stored.size,
        mime_type=stored.content_type,
        description=description,
        include_in_report=include_in_report,
        created_by=uploader.id,
    )
    db.add(evidence)
    if not commit:
        await db.flush()
        return evidence
    await db.commit()
    await db.refresh(evidence)
    evidence.created_by_username = uploader.username
    evidence.created_by_full_name = uploader.full_name
    evidence.created_by_profile_photo = uploader.profile_photo
    return evidence
