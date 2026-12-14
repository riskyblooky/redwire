from pydantic import BaseModel, Field, field_validator, ConfigDict
from typing import Optional, List
from models.intel_item import IntelItemType, IntelSeverity, IntelReviewStatus
from utils.ssrf import validate_outbound_url_sync, OutboundURLError
from schemas._field_limits import (
    CVE_ID,
    ENUM_STR,
    FEED_URL,
    LONG_TEXT,
    NAME,
    SHORT_ENUM_STR,
    SHORT_LABEL,
    SLUG,
    TITLE,
    URL,
    IdStr,
    ID_LIST,
)
from schemas.base import Instant, ResponseModel
from utils.listing import MAX_QUERY_LENGTH


# ── Intel Feed Schemas ───────────────────────────────────────────

class IntelFeedCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=NAME)
    url: str = Field(..., min_length=1, max_length=FEED_URL)
    feed_type: str = Field("RSS", max_length=SHORT_ENUM_STR)
    enabled: bool = True
    verify_tls: bool = True

    @field_validator("url")
    @classmethod
    def _validate_url(cls, v: str) -> str:
        # SSRF guard (GHSA-f33c-g6w5-6xm6): refuse to store a feed URL that
        # points at a non-public address. Re-checked at fetch time too.
        try:
            validate_outbound_url_sync(v)
        except OutboundURLError as e:
            raise ValueError(str(e))
        return v


class IntelFeedUpdate(BaseModel):
    """Partial update: only the fields sent change."""
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    url: Optional[str] = Field(None, min_length=1, max_length=FEED_URL)
    feed_type: Optional[str] = Field(None, max_length=SHORT_ENUM_STR)
    enabled: Optional[bool] = None
    verify_tls: Optional[bool] = None

    @field_validator("url")
    @classmethod
    def _validate_url(cls, v: Optional[str]) -> Optional[str]:
        return v if v is None else IntelFeedCreate._validate_url(v)


class IntelFeedResponse(BaseModel):
    id: str
    name: str
    url: str
    feed_type: str
    enabled: bool
    verify_tls: bool = True
    # Health: last_fetched_at is the last successful fetch; last_error /
    # last_error_at the most recent failure (kept after a later success).
    last_fetched_at: Optional[Instant] = None
    last_error: Optional[str] = None
    last_error_at: Optional[Instant] = None
    item_count: int = 0
    created_at: Instant

    model_config = ConfigDict(from_attributes=True)


# ── Intel Item Schemas ───────────────────────────────────────────

# GHSA-7f5w-xj7p-cjj4: constrain source_url to safe web schemes at the
# API boundary. Prior to this the field was `Optional[str]` with no
# scheme check, so an operator could store a `javascript:` URI that
# the finding-detail page then rendered verbatim as `<a href=...>`,
# producing stored XSS on click. Backend rejection is the single load-
# bearing gate; frontend defensive gates layer on top of it.
_SAFE_SOURCE_URL_SCHEMES = ("http://", "https://")


def _validate_source_url(v: Optional[str]) -> Optional[str]:
    if v is None or v == "":
        return v
    if not v.lower().startswith(_SAFE_SOURCE_URL_SCHEMES):
        raise ValueError("source_url must be an http:// or https:// URL")
    return v


class IntelItemCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=TITLE)
    content: Optional[str] = Field(None, max_length=LONG_TEXT)
    source: Optional[str] = Field("manual", max_length=SHORT_LABEL)
    source_url: Optional[str] = Field(None, max_length=URL)
    item_type: IntelItemType = IntelItemType.OTHER
    severity: Optional[IntelSeverity] = None
    cve_id: Optional[str] = Field(None, max_length=CVE_ID)
    published_at: Optional[Instant] = None

    _v_source_url = field_validator("source_url")(_validate_source_url)


class IntelItemUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=TITLE)
    content: Optional[str] = Field(None, max_length=LONG_TEXT)
    source: Optional[str] = Field(None, max_length=SHORT_LABEL)
    source_url: Optional[str] = Field(None, max_length=URL)
    item_type: Optional[IntelItemType] = None
    severity: Optional[IntelSeverity] = None
    cve_id: Optional[str] = Field(None, max_length=CVE_ID)

    _v_source_url = field_validator("source_url")(_validate_source_url)


class IntelLinkedEntitySummary(BaseModel):
    id: str
    title: str
    type: str  # "finding", "testcase", "note"

class IntelItemResponse(BaseModel):
    id: str
    title: str
    content: Optional[str] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    item_type: IntelItemType
    severity: Optional[IntelSeverity] = None
    cve_id: Optional[str] = None
    published_at: Optional[Instant] = None
    feed_id: Optional[str] = None
    review_status: IntelReviewStatus = IntelReviewStatus.NEW
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[Instant] = None
    created_by: Optional[str] = None
    created_at: Instant
    updated_at: Instant
    linked_count: int = 0

    reviewed_by_username: Optional[str] = None
    reviewed_by_full_name: Optional[str] = None
    reviewed_by_profile_photo: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class IntelAttachmentResponse(BaseModel):
    id: str
    intel_item_id: str
    original_filename: str
    file_size: int
    mime_type: Optional[str] = None
    created_by: Optional[str] = None
    created_at: Instant

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class IntelItemDetailResponse(IntelItemResponse):
    linked_findings: List[IntelLinkedEntitySummary] = []
    linked_testcases: List[IntelLinkedEntitySummary] = []
    linked_notes: List[IntelLinkedEntitySummary] = []
    attachments: List[IntelAttachmentResponse] = []


# ── Link/Unlink Schemas ─────────────────────────────────────────

class IntelLinkRequest(BaseModel):
    entity_type: str = Field(..., max_length=ENUM_STR)  # "finding", "testcase", "note"
    entity_id: str = Field(..., max_length=SLUG)



# ── Review state ─────────────────────────────────────────────────

# One request marks at most this many items: the largest page the list
# serves (max_limit on GET /intel/items), so "select the page" always fits.
MAX_REVIEW_BATCH = 500


class IntelReviewRequest(BaseModel):
    intel_item_ids: List[IdStr] = Field(..., min_length=1, max_length=MAX_REVIEW_BATCH)
    review_status: IntelReviewStatus


class IntelItemFilter(BaseModel):
    """The filters GET /intel/items takes, for acting on every match."""
    q: Optional[str] = Field(None, max_length=MAX_QUERY_LENGTH)
    item_type: List[str] = Field([], max_length=50)
    severity: List[str] = Field([], max_length=10)
    review_status: List[IntelReviewStatus] = Field([], max_length=3)
    feed_id: List[IdStr] = Field([], max_length=ID_LIST)


class IntelReviewByFilterRequest(BaseModel):
    filter: IntelItemFilter
    review_status: IntelReviewStatus


class IntelReviewResult(ResponseModel):
    updated: int
    review_status: IntelReviewStatus


# ── Settings ─────────────────────────────────────────────────────

class IntelSettings(ResponseModel):
    # Delete feed items that are REVIEWED / DISMISSED, linked to nothing and
    # without attachments, this many days after review. 0 = keep forever.
    retention_days: int = 0


class IntelSettingsUpdate(BaseModel):
    retention_days: int = Field(..., ge=0, le=3650)


class FeedRefresh(ResponseModel):
    new_items: int
    feeds_processed: int
