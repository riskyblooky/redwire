"""Render jobs (``routers/report_jobs.py``, ``utils/reports/jobs.py``)."""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from schemas._field_limits import REPORT_LABEL, UUID_FIELD
from schemas.base import ResponseModel, Timestamp
from schemas.report import ReportConfiguration, ReportFormat

# The formats a job builds. The JSON exports stay on /reports/generate
# (a streamed zip of the engagement's data, not a report).
JOB_FORMATS = (ReportFormat.PDF, ReportFormat.DOCX, ReportFormat.HTML, ReportFormat.MARKDOWN, ReportFormat.XLSX)
MAX_BUNDLE_ITEMS = 6


class ReportJobItem(BaseModel):
    """One file of a bundle. Omitted fields take the request's top-level
    value (``layout_id``, ``report_format``, ``docx_template_id``);
    everything else (engagement, theme, marking profile,
    selection, reference / version, draft, PDF password) is shared."""
    layout_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    report_format: Optional[ReportFormat] = None
    docx_template_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    # Ignored since 2.9 (one PDF engine); accepted for one release.
    pdf_engine: Optional[Literal["reportlab", "weasyprint"]] = None
    # What the file is ("Executive brief"); default: the layout's name.
    label: Optional[str] = Field(None, max_length=80)


class ReportJobRequest(ReportConfiguration):
    """The /reports/generate body, plus:

    - ``bundle``: build several files from one request (at most six), each
      an item above. Without it the job builds the one file the top-level
      fields describe.
    - ``zip``: also a zip of every file (when there are two or more).
    - ``save_to_engagement``: save each file to the engagement as it is
      built, as POST /reports/jobs/{id}/files/{file_id}/save does (finding
      numbers, settings and SHA-256 recorded per file). Needs evidence_create too.
    - ``pin``: with ``save_to_engagement``, pin the first saved file as the
      engagement's current report."""
    bundle: Optional[List[ReportJobItem]] = Field(None, min_length=1, max_length=MAX_BUNDLE_ITEMS)
    zip: bool = False
    save_to_engagement: bool = False
    pin: bool = False

    @model_validator(mode='after')
    def _password_is_for_pdf(self):
        # Overrides the base check: in a bundle the password protects the
        # PDF files among the items.
        if self.pdf_password is None:
            return self
        formats = ([i.report_format or self.report_format for i in self.bundle] if self.bundle
                   else [self.report_format])
        if ReportFormat.PDF not in formats:
            raise ValueError('pdf_password applies to PDF reports only')
        return self

    @model_validator(mode='after')
    def _job_formats(self):
        formats = ([i.report_format or self.report_format for i in self.bundle] if self.bundle
                   else [self.report_format])
        bad = sorted({f.value for f in formats if f not in JOB_FORMATS})
        if bad:
            raise ValueError(f'a render job builds pdf, docx, html, markdown or xlsx files, not {", ".join(bad)} '
                             '(use /reports/generate for the JSON exports)')
        return self


class ReportJobFileSave(BaseModel):
    """Save a finished job's file to its engagement. The file itself is never
    sent: the server saves the copy it built."""
    label: Optional[str] = Field(None, max_length=REPORT_LABEL)
    # Make it the engagement's current report.
    pin: bool = False


class ReportJobItemStatus(ResponseModel):
    label: str
    layout_id: str
    layout_name: str
    report_format: str
    # pending → running → done | failed
    state: str
    error: Optional[str] = None


class ReportJobFile(ResponseModel):
    n: int
    # report: a built file; zip: every file of the job in one zip.
    kind: Literal['report', 'zip']
    filename: str
    size: int
    media_type: str
    sha256: Optional[str] = None
    label: Optional[str] = None
    report_format: Optional[str] = None
    # The index of the item it came from (None for the zip).
    item: Optional[int] = None
    # What the reader should know (placeholder text left in, images left out...).
    warning: Optional[str] = None
    marking_warnings: int = 0
    # Saved to the engagement (save_to_engagement, or saved since): its records, or why not.
    saved_report_id: Optional[str] = None
    saved_evidence_id: Optional[str] = None
    save_error: Optional[str] = None
    download_url: str


class ReportJobResponse(ResponseModel):
    id: str
    # queued | running | done | failed | cancelled
    state: str
    engagement_id: str
    engagement_name: Optional[str] = None
    created_at: Timestamp
    started_at: Optional[Timestamp] = None
    finished_at: Optional[Timestamp] = None
    # When a finished job's files and record are deleted.
    expires_at: Optional[Timestamp] = None
    # While queued or running: 1 = its turn (or running), 2 = one job ahead...
    queue_position: Optional[int] = None
    progress: Optional[str] = None
    error: Optional[str] = None
    cancel_requested: bool = False
    zip: bool = False
    save_to_engagement: bool = False
    items: List[ReportJobItemStatus]
    files: List[ReportJobFile]
