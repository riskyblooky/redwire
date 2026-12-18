from typing import Any, Optional

from pydantic import BaseModel, Field

from schemas._field_limits import NAME, REPORT_LABEL, UUID_FIELD
from schemas.base import Instant, ResponseModel
from schemas.user_ref import UserRef


class EngagementReportUpdate(BaseModel):
    """PATCH /engagements/{id}/reports/{report_id}: the label (null or ""
    clears it) and, for an outside report, where it came from."""
    label: Optional[str] = Field(None, max_length=REPORT_LABEL)
    produced_in: Optional[str] = Field(None, max_length=NAME)


class EngagementReportMark(BaseModel):
    """POST /engagements/{id}/reports/mark: record an existing Evidence file
    of this engagement as a report produced elsewhere."""
    evidence_id: str = Field(..., max_length=UUID_FIELD)
    label: Optional[str] = Field(None, max_length=REPORT_LABEL)
    produced_in: Optional[str] = Field(None, max_length=NAME)
    pin: bool = False


class EngagementReportResponse(ResponseModel, UserRef("generated_by")):
    id: str
    engagement_id: str
    evidence_id: str
    source: str                      # GENERATED | UPLOADED
    format: str
    layout_id: Optional[str] = None
    layout_name: Optional[str] = None
    theme_id: Optional[str] = None
    theme_name: Optional[str] = None
    docx_template_id: Optional[str] = None
    docx_template_name: Optional[str] = None
    settings: Optional[dict[str, Any]] = None
    label: Optional[str] = None
    produced_in: Optional[str] = None
    is_pinned: bool
    # The engagement's current report: the pinned one, else the newest.
    is_current: bool = False
    generated_at: Instant
    updated_at: Instant
    # The file (its Evidence row).
    filename: str
    file_size: int
    mime_type: Optional[str] = None
