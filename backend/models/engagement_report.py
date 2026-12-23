"""A report produced for an engagement: the record behind a report file.

The file itself stays an ``Evidence`` row (chain of custody, downloads,
marking); this row says it is a report and how it was made: format,
layout / theme / Word template (ids while they exist, names as a snapshot
so a deleted template still shows what was used), the generator settings
for "regenerate with the same settings", who made it and when.

One report per engagement may be pinned (the partial unique index). The
engagement's *current* report is the pinned one, else the newest.
Deleting the Evidence file deletes this row (FK cascade); nothing else is
pinned in its place.

Issuing a report records that it went to the client and fixes the finding
numbers it printed (``finding_numbers``) on the findings for good. An issued
version is a DRAFT (sent for review or comment) or the FINAL document; when
report review is required, a final can only follow a reviewed and approved
draft (``ReportReview``, utils/report_review.py).
"""
import enum
import uuid

from sqlalchemy import JSON, Boolean, Column, DateTime, Enum as SAEnum, ForeignKey, Index, String, text

from database import AuditMixin, Base


# EngagementReport.issue_status values (a plain string, as FindingReview.status).
ISSUE_DRAFT = "DRAFT"
ISSUE_FINAL = "FINAL"
ISSUE_STATUSES = (ISSUE_DRAFT, ISSUE_FINAL)


class ReportSource(str, enum.Enum):
    GENERATED = "GENERATED"  # saved from the Reporting tab's generator
    UPLOADED = "UPLOADED"    # produced elsewhere: uploaded, or an Evidence file marked as a report


class EngagementReport(Base, AuditMixin):
    __tablename__ = "engagement_reports"
    __table_args__ = (
        # At most one pinned report per engagement.
        Index("uq_engagement_reports_one_pinned", "engagement_id", unique=True,
              postgresql_where=text("is_pinned")),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    engagement_id = Column(String, ForeignKey("engagements.id", ondelete="CASCADE"), nullable=False, index=True)
    # One report record per file.
    evidence_id = Column(String, ForeignKey("evidence.id", ondelete="CASCADE"), nullable=False, unique=True)
    source = Column(SAEnum(ReportSource, name="reportsource"), nullable=False)
    # pdf / html / markdown / docx / json_zip / json_layout_zip (ReportFormat
    # values), or for an outside report whatever its extension says.
    format = Column(String(20), nullable=False)

    layout_id = Column(String, ForeignKey("report_layouts.id", ondelete="SET NULL"), nullable=True)
    layout_name = Column(String(500), nullable=True)
    theme_id = Column(String, ForeignKey("report_themes.id", ondelete="SET NULL"), nullable=True)
    theme_name = Column(String(255), nullable=True)
    docx_template_id = Column(String, ForeignKey("report_docx_templates.id", ondelete="SET NULL"), nullable=True)
    docx_template_name = Column(String(255), nullable=True)
    # The generator request (format, layout, theme, marking profile, picked
    # findings / test cases / cleanup, Word template), for regenerating.
    settings = Column(JSON, nullable=True)

    label = Column(String(100), nullable=True)        # "Draft v2", "Final delivered"
    produced_in = Column(String(255), nullable=True)  # uploaded only: the system it came from
    is_pinned = Column(Boolean, nullable=False, default=False, server_default="false")

    # The finding numbers this report printed, {finding_id: number} (F03 =
    # 3), worked out when a generated report is saved; issuing it fixes
    # them on the findings (utils/report_issue.py). Null for uploaded
    # reports and for reports saved before numbers were recorded.
    finding_numbers = Column(JSON, nullable=True)
    # Issued: sent to the client. Permanent (there is no un-issue). Issuing
    # a generated report fixes its findings' numbers; an uploaded one is
    # only recorded as issued.
    issued_at = Column(DateTime, nullable=True)
    issued_by = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # The report's reference and version ("RT-2026-014", "1.0"): what a
    # generated report printed (its generate request, else the theme's), or
    # what the Issue dialog records. The issued version is what was sent.
    reference = Column(String(120), nullable=True)
    version = Column(String(40), nullable=True)
    # SHA-256 (hex) of the file: set when it is saved or uploaded; for an
    # older report or a file marked as one, worked out when it is issued.
    file_sha256 = Column(String(64), nullable=True)
    # What an issued version is: DRAFT or FINAL (ISSUE_STATUSES). Null until
    # it is issued. Reports issued before drafts and finals were told apart
    # are FINAL, or DRAFT when the file was generated as a draft.
    issue_status = Column(String(16), nullable=True)
    # A final issued while the engagement's latest issued version was a
    # draft: that draft, and the approvals it had then ([{reviewer_id,
    # name, at}], a snapshot: a reviewer deleted since still shows).
    approved_from_id = Column(String, ForeignKey("engagement_reports.id", ondelete="SET NULL"), nullable=True)
    approvals = Column(JSON, nullable=True)
