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
