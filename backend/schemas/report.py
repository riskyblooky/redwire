import re

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from typing import Any, Dict, List, Literal, Optional
from enum import Enum

from schemas._field_limits import (CLASSIFICATION_LEVEL, CLASSIFICATION_SUFFIX, LONG_TEXT, REPORT_REFERENCE,
                                   REPORT_VERSION, TITLE, UUID_FIELD)
from schemas.base import ResponseModel


class ReportFormat(str, Enum):
    PDF = "pdf"
    MARKDOWN = "markdown"
    HTML = "html"
    JSON_ZIP = "json_zip"
    JSON_LAYOUT_ZIP = "json_layout_zip"
    DOCX = "docx"
    # Findings spreadsheet: one row per included finding.
    XLSX = "xlsx"


PDF_PASSWORD_MAX = 32
_PDF_PASSWORD_RE = re.compile(r'[\x20-\x7e]+')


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
    # The report's reference ("RT-2026-014") and version ("1.0"): printed on
    # the cover / title block and used in the file name. Blank → the
    # theme's (deprecated) report_reference / report_version.
    reference: Optional[str] = Field(None, max_length=REPORT_REFERENCE)
    version: Optional[str] = Field(None, max_length=REPORT_VERSION)
    # A draft copy: PDF pages carry a diagonal DRAFT watermark, the HTML and
    # Word reports a draft banner. Turned off for the version that is issued.
    draft: bool = True
    # PDF only: password needed to open the file. Write-only: never stored
    # with the saved report (its settings record password_protected) and
    # never logged. The PDF's standard security handler reads at most 32
    # characters, from the Latin-1 range a viewer can type.
    pdf_password: Optional[SecretStr] = Field(None, min_length=1, max_length=PDF_PASSWORD_MAX)
    # PDF only: which engine builds the file while both exist
    # (docs/report-engine-weasyprint.md 10.1): anyone who may generate may
    # ask for "reportlab" (the Classic fallback) or "weasyprint" for one
    # generation; PDF_ENGINE_FORCE still wins (utils/reports/paged/engine.py).
    # None → the site default. A saved report's settings record the engine
    # actually used (pdf_engine) and the one asked for (pdf_engine_requested).
    pdf_engine: Optional[Literal["reportlab", "weasyprint"]] = None

    @field_validator('pdf_password')
    @classmethod
    def _password_chars(cls, v):
        if v is not None and not _PDF_PASSWORD_RE.fullmatch(v.get_secret_value()):
            raise ValueError('use printable ASCII characters only (letters, digits, punctuation, spaces)')
        return v

    @model_validator(mode='after')
    def _password_is_for_pdf(self):
        if self.pdf_password is not None and self.report_format != ReportFormat.PDF:
            raise ValueError('pdf_password applies to PDF reports only')
        return self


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
    # The PDF engine the report would be built with (as on the generate
    # request): the new engine adds a size warning when the report is near
    # its memory ceiling.
    pdf_engine: Optional[Literal["reportlab", "weasyprint"]] = None
    # The format about to be generated: block notes (block_unsupported) then
    # name only the blocks it leaves out. None: every block some document
    # format leaves out, with the formats.
    report_format: Optional[ReportFormat] = None


class PreflightStatusCount(ResponseModel):
    status: str          # status key
    label: str           # the configured label, as the app shows it
    count: int


class PreflightWarning(ResponseModel):
    # placeholder | no_evidence | missing_fields | missing_image |
    # excluded_reference | possible_secret | too_large | block_unsupported |
    # unknown_variable | no_baseline (a retest results block with no issued
    # report to compare with)
    kind: str
    message: str
    finding_id: Optional[str] = None
    section_id: Optional[str] = None
    # The evidence file it is about (missing_image / possible_secret in a caption).
    evidence_id: Optional[str] = None
    # Which field ("Description", "Evidence caption", ...), when it is about one.
    field: Optional[str] = None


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
    # A layout with no findings block holds no finding, but its counts (key
    # facts, risk overview, counts.* variables) are of every finding picked:
    # how many those are, by status (numbers only reach the report).
    counted: int = 0
    counted_by_status: List[PreflightStatusCount] = []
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
    # The PDF engines (docs/report-engine-weasyprint.md 10.1), so the
    # generator can label its engine choice: the one used when the request
    # names none (the operator's forced engine, else the site default), and
    # whether the operator forced it (then the choice changes nothing).
    pdf_engine_default: Literal["reportlab", "weasyprint"] = "weasyprint"
    pdf_engine_forced: bool = False


class BlockPreviewBlock(BaseModel):
    """An unsaved block, as the layout editor holds it."""
    model_config = ConfigDict(extra="forbid")

    block_type: str = Field(..., max_length=40)
    title: str = Field("", max_length=TITLE)
    content: Optional[str] = Field("", max_length=LONG_TEXT)
    options: Optional[Dict[str, Any]] = None
    content_ref_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    classification_level: Optional[str] = Field(None, max_length=CLASSIFICATION_LEVEL)
    classification_suffix: Optional[str] = Field(None, max_length=CLASSIFICATION_SUFFIX)
    page_break_before: Optional[bool] = False


class BlockPreviewRequest(BaseModel):
    """``POST /reports/preview-block``: one block of a layout, with the
    engagement's real data. Either ``section_id`` (a saved block of the
    layout) or ``block`` (unsaved values), not both. The layout supplies its
    settings; theme and marking profile resolve as for /generate."""
    model_config = ConfigDict(extra="forbid")

    engagement_id: str = Field(..., max_length=UUID_FIELD)
    layout_id: str = Field(..., max_length=UUID_FIELD)
    section_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    block: Optional[BlockPreviewBlock] = None
    theme_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    marking_profile_id: Optional[str] = Field(None, max_length=UUID_FIELD)

    @model_validator(mode="after")
    def _one_source(self):
        if (self.section_id is None) == (self.block is None):
            raise ValueError("Send either section_id (a saved block) or block (unsaved values), not both.")
        return self


class BlockPreviewPage(BaseModel):
    number: int
    width: int
    height: int
    #: ``data:image/png;base64,...``
    image: str


class BlockPreviewResponse(BaseModel):
    pages: List[BlockPreviewPage]
    # Pages the block's preview has (only the first few are returned).
    page_count: int
    render_ms: int
    # Detail entries (findings, test cases, cleanup artifacts) printed per
    # block: a preview stops after this many.
    limit_items: int
