from pydantic import BaseModel, Field
from typing import List, Optional
from enum import Enum

from schemas._field_limits import UUID_FIELD
from schemas.base import ResponseModel


class ReportFormat(str, Enum):
    PDF = "pdf"
    MARKDOWN = "markdown"
    HTML = "html"
    JSON_ZIP = "json_zip"
    JSON_LAYOUT_ZIP = "json_layout_zip"
    DOCX = "docx"


class ReportConfiguration(BaseModel):
    engagement_id: str = Field(..., max_length=UUID_FIELD)
    layout_id: str = Field(..., max_length=UUID_FIELD)
    report_format: ReportFormat = ReportFormat.PDF
    exclude_severities: List[str] = []
    theme_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    # Portion marking profile. None → fall back to the engagement's profile,
    # then the default profile, then no marking.
    marking_profile_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    include_evidence: bool = True
    finding_ids: Optional[List[str]] = None      # None = all, [] = none, [...] = specific
    testcase_ids: Optional[List[str]] = None
    cleanup_ids: Optional[List[str]] = None
    # Word template (report_docx_templates) for DOCX. None → the default
    # template, else the built-in starter.
    docx_template_id: Optional[str] = Field(None, max_length=UUID_FIELD)


class SavedReport(ResponseModel):
    """The generated report, stored as an engagement attachment (evidence)."""
    id: str                          # the Evidence row
    report_id: Optional[str] = None  # its EngagementReport record
    filename: str
    file_size: int
    message: str


class ReportSigningKey(ResponseModel):
    """The public half of REPORT_SIGNING_KEY, for verify_html_report.py."""
    algorithm: str
    key_id: str
    public_key: str          # base64 of the 32-byte Ed25519 public key
    public_key_pem: str


class ReportPreflightRequest(BaseModel):
    """What the Reporting tab is about to generate: the same layout and item
    selection as the generate request."""
    engagement_id: str = Field(..., max_length=UUID_FIELD)
    layout_id: str = Field(..., max_length=UUID_FIELD)
    exclude_severities: List[str] = []
    finding_ids: Optional[List[str]] = None      # None = all


class PreflightStatusCount(ResponseModel):
    status: str          # status key
    label: str           # the configured label, as the app shows it
    count: int


class PreflightWarning(ResponseModel):
    # placeholder | no_evidence | missing_fields
    kind: str
    message: str
    finding_id: Optional[str] = None
    section_id: Optional[str] = None


class ReportPreflight(ResponseModel):
    """Which findings the report will hold, and cheap checks on its content."""
    has_findings_section: bool
    included: int
    included_by_status: List[PreflightStatusCount]
    # Left out by status role (Withdrawn), by the item selection or severity
    # filter, or because the layout has no Findings section.
    excluded_by_status: List[PreflightStatusCount]
    excluded_by_selection: int
    excluded_by_layout: int
    warnings: List[PreflightWarning]
    # Finding numbers: whether this engagement has issued a report (so some
    # numbers are permanent); of the included findings, how many have a
    # permanent number and how many get a new provisional one (from
    # numbers_new_first to numbers_new_last, e.g. F09 to F11).
    numbers_fixed: bool = False
    numbers_permanent: int = 0
    numbers_new: int = 0
    numbers_new_first: Optional[str] = None
    numbers_new_last: Optional[str] = None
