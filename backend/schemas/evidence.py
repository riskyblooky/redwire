from pydantic import BaseModel, Field, ConfigDict
from typing import Any, Optional
from schemas._field_limits import (
    CLASSIFICATION_LEVEL,
    CLASSIFICATION_SUFFIX,
    NAME,
    SHORT_DESCRIPTION,
    UUID_FIELD,
)
from schemas.base import Instant, ResponseModel, read_fields
from schemas.user_ref import UserRef

class EvidenceBase(BaseModel):
    original_filename: str = Field(..., max_length=NAME)
    description: Optional[str] = Field(None, max_length=SHORT_DESCRIPTION)
    include_in_report: Optional[bool] = True
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)

class EvidenceUpdate(BaseModel):
    """PATCH /evidence/{id}: every field optional; only the ones sent apply.
    A null classification or link clears it."""
    # Caps are the column sizes (models/evidence.py).
    description: Optional[str] = Field(None, max_length=SHORT_DESCRIPTION)
    include_in_report: Optional[bool] = None
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    finding_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    testcase_id: Optional[str] = Field(None, max_length=UUID_FIELD)


class EvidenceCreate(EvidenceBase):
    finding_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    testcase_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    engagement_id: Optional[str] = Field(None, max_length=UUID_FIELD)

class EvidenceResponse(read_fields(EvidenceBase), UserRef("created_by")):
    id: str
    finding_id: Optional[str] = None
    testcase_id: Optional[str] = None
    engagement_id: Optional[str] = None
    filename: str
    file_path: str
    file_size: int
    mime_type: Optional[str]
    created_at: Instant
    updated_at: Instant
    updated_by: Optional[str] = None
    unresolved_thread_count: Optional[int] = 0
    finding_title: Optional[str] = None
    testcase_title: Optional[str] = None
    # Parent finding's status, so the UI can warn before an edit that the
    # chain-of-custody lock (VERIFIED → immutable) will reject.
    finding_status: Optional[str] = None
    # Its EngagementReport record when the file is a report (engagement evidence list).
    report_id: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ── Responses ───────────────────────────────────────────────────────────


class DownloadToken(ResponseModel):
    """Single-use token for GET /evidence/{id}/download?token=… (an <img>
    or link can't send the Authorization header)."""
    token: str


class ExifData(ResponseModel):
    exif: dict[str, Any]  # tag name -> value (images only; {} otherwise)
    has_exif: bool


class ExifStripped(ResponseModel):
    message: str
    date_taken: Optional[str] = None  # kept: when the shot was taken
    new_file_size: int
