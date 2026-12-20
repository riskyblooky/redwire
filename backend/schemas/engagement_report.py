from typing import Any, Optional

from pydantic import BaseModel, Field

from schemas._field_limits import NAME, REPORT_LABEL, REPORT_REFERENCE, REPORT_VERSION, UUID_FIELD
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


class EngagementReportIssue(BaseModel):
    """POST /engagements/{id}/reports/{report_id}/issue: record that this
    report went to the client. Issuing a generated report fixes the finding
    numbers it printed for good. ``label`` (sent) replaces the report's
    label, e.g. "Final v1.0"; ``pin`` makes it the current report."""
    label: Optional[str] = Field(None, max_length=REPORT_LABEL)
    pin: bool = True
    # The reference and version it went out as (sent → replace the
    # report's; null or "" clears). Prefilled with what it printed.
    reference: Optional[str] = Field(None, max_length=REPORT_REFERENCE)
    version: Optional[str] = Field(None, max_length=REPORT_VERSION)
    # A report generated as a draft (watermarked) is refused (409) unless
    # this is true.
    issue_draft: bool = False


class EngagementReportResponse(ResponseModel, UserRef("generated_by"), UserRef("issued_by")):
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
    # Findings it printed (generated reports saved with their numbers).
    finding_count: Optional[int] = None
    # Issued: sent to the client (permanent).
    issued_at: Optional[Instant] = None
    # Reference and version it printed / was issued as.
    reference: Optional[str] = None
    version: Optional[str] = None
    # SHA-256 (hex) of the file; null until worked out (older reports: at issue).
    file_sha256: Optional[str] = None
    # Generated as a draft (watermarked).
    draft: bool = False


class EngagementReportIssued(ResponseModel):
    """The issued report, and what issuing did to the finding numbers."""
    report: EngagementReportResponse
    # Findings whose number became permanent with this issue.
    numbers_fixed: int = 0
    # Of those, findings that couldn't keep the number this report printed
    # (another report issued since gave it out) and got the next free one.
    numbers_moved: int = 0
    # Findings the report printed that already had a permanent number.
    numbers_kept: int = 0
