from typing import Any, Literal, Optional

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
    # DRAFT (for review or comment) or FINAL. Unset: DRAFT for a file
    # generated as a draft (watermarked), else FINAL. A watermarked file
    # can't be issued as FINAL, nor a generated final copy as DRAFT (409):
    # the file says what it is. When report review is required, FINAL is a
    # 409 until the latest issued draft is approved (utils/report_review.py).
    status: Optional[Literal["DRAFT", "FINAL"]] = None
    # Before drafts were issued as such: true issued a watermarked file
    # anyway. Now the same as status DRAFT when status isn't sent.
    issue_draft: bool = False


class ReportReviewCreate(BaseModel):
    """POST /engagements/{id}/reports/{report_id}/reviews."""
    status: Literal["APPROVED", "CHANGES_REQUESTED"]


class ReportReviewResponse(ResponseModel, UserRef("reviewer")):
    """``reviewer`` is None once the reviewer's account is deleted."""
    id: str
    report_id: str
    status: str                      # APPROVED | CHANGES_REQUESTED
    created_at: Instant
    updated_at: Instant


class ReportApproval(ResponseModel):
    """An approval a final recorded from the draft it followed (a snapshot;
    ``name`` as it was then, ``reviewer`` the user's id while they exist)."""
    reviewer: Optional[str] = None
    name: str = ""
    at: Optional[str] = None


class ReportReviewState(ResponseModel):
    """GET /engagements/{id}/reports/review-state: the review policy and
    whether a final version can be issued now."""
    required: bool
    min_approvals: int
    # The latest issued version when it is a draft (what a final follows).
    draft_id: Optional[str] = None
    approvals: int = 0
    changes_requested: int = 0
    final_allowed: bool = True
    # Why a final can't be issued now (null when it can).
    final_blocked_reason: Optional[str] = None
    # The caller can submit reviews on this engagement (report_generate).
    can_review: bool = False
    # The caller can issue a final version (report_finalize).
    can_finalize: bool = False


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
    # Issued as DRAFT or FINAL (null until issued).
    issue_status: Optional[str] = None
    # A final: the draft it followed and the approvals that draft had.
    approved_from_id: Optional[str] = None
    approvals: list[ReportApproval] = []
    # An issued draft: its reviews (latest verdict per reviewer), and
    # whether it is still open for review (the latest issued version).
    reviews: list[ReportReviewResponse] = []
    review_open: bool = False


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
