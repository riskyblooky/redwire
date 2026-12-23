"""Engagement reports: the record behind a saved or uploaded report file.

Shared by the save-to-engagement route (routers/reports.py), the report
routes (routers/engagement_reports.py) and the engagement import. Helpers
here add / flush and leave the commit to the caller.
"""
from __future__ import annotations

import os
import re
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models.engagement_report import EngagementReport
from models.evidence import Evidence

# File extension -> report format (ReportFormat values where one applies).
_EXT_FORMAT = {
    ".pdf": "pdf", ".html": "html", ".htm": "html", ".md": "markdown", ".markdown": "markdown",
    ".docx": "docx", ".doc": "doc", ".zip": "zip", ".odt": "odt", ".rtf": "rtf", ".txt": "txt",
    ".pptx": "pptx", ".xlsx": "xlsx",
}


def format_from_filename(filename: Optional[str]) -> str:
    """The report format a file name implies: pdf / html / markdown / docx
    / zip ..., else its bare extension (cut to the column), else "other"."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in _EXT_FORMAT:
        return _EXT_FORMAT[ext]
    return ext.lstrip(".")[:20] or "other"


def clean_identity(value) -> Optional[str]:
    """A reference / version as stored: whitespace collapsed, None when blank."""
    value = " ".join(str(value or "").split())
    return value or None


def report_identity(config, theme) -> tuple[Optional[str], Optional[str]]:
    """(reference, version) a report generated with ``config`` (a
    ReportConfiguration) prints: the request's own, else the theme's
    deprecated report_reference / report_version, per field."""
    ref = clean_identity(getattr(config, "reference", None)) or clean_identity(getattr(theme, "report_reference", None))
    ver = clean_identity(getattr(config, "version", None)) or clean_identity(getattr(theme, "report_version", None))
    return ref, ver


# Characters a file name part keeps: letters and digits (any script), "." and
# "-". Whitespace and "_" become "-" so "_" only ever separates the parts.
_NAME_DROP = re.compile(r"[^\w.\-]+", re.UNICODE)


def _name_part(value, limit: int) -> str:
    v = " ".join(str(value or "").split()).replace("_", " ")
    v = _NAME_DROP.sub("-", v.replace(" ", "-"))
    v = re.sub(r"-{2,}", "-", v).strip("-.")
    return v[:limit].strip("-.")


def report_file_stem(client: Optional[str], reference: Optional[str], version: Optional[str],
                     engagement_name: Optional[str]) -> Optional[str]:
    """``<Client>_<Reference>_<Version>_<Engagement>``, each part cleaned for a
    file name and left out when empty (the engagement too when it repeats
    the client); a version that starts with a digit gets a "v" ("1.0" →
    "v1.0"). None when the report has neither a reference nor a version:
    the caller keeps the older ``Report_<engagement>`` name."""
    ref, ver = _name_part(reference, 60), _name_part(version, 30)
    if not ref and not ver:
        return None
    if ver and ver[0].isdigit():
        ver = f"v{ver}"
    cli, eng = _name_part(client, 50), _name_part(engagement_name, 80)
    if eng and eng.lower() == cli.lower():
        eng = ""
    return "_".join(p for p in (cli, ref, ver, eng) if p)


def report_filename(engagement, reference: Optional[str], version: Optional[str], ext: str,
                    kind: str = "Report") -> str:
    """The file name a generated report downloads / is saved as:
    ``Acme_RT-2026-014_v1.0_Internal-Pentest.pdf``; ``Report_<engagement>.pdf``
    (``kind`` first) when it has no reference or version. ``kind`` other
    than "Report" ("Findings", "Export") is appended to the new form."""
    stem = report_file_stem(getattr(engagement, "client_name", None), reference, version,
                            getattr(engagement, "name", None))
    if stem is None:
        eng = (getattr(engagement, "name", None) or "engagement").replace(" ", "_").replace("/", "_")
        return f"{kind}_{eng}.{ext}"
    return f"{stem}.{ext}" if kind == "Report" else f"{stem}_{kind}.{ext}"


async def current_report_id(db: AsyncSession, engagement_id: str) -> Optional[str]:
    """The engagement's current report: the pinned one, else the newest."""
    return (await db.execute(
        select(EngagementReport.id)
        .where(EngagementReport.engagement_id == engagement_id)
        .order_by(EngagementReport.is_pinned.desc(), EngagementReport.created_at.desc(),
                  EngagementReport.id.desc())
        .limit(1)
    )).scalar_one_or_none()


async def set_pinned(db: AsyncSession, report: EngagementReport, pinned: bool) -> None:
    """Pin (unpinning whichever other report was pinned) or unpin. Flushes,
    so the old pin is cleared before the partial unique index sees the new one."""
    if pinned:
        await db.execute(
            update(EngagementReport)
            .where(EngagementReport.engagement_id == report.engagement_id,
                   EngagementReport.id != report.id,
                   EngagementReport.is_pinned.is_(True))
            .values(is_pinned=False)
            .execution_options(synchronize_session="fetch")
        )
        await db.flush()
    report.is_pinned = pinned
    await db.flush()


# Formats the draft option watermarks (the generate request's ``draft``).
DRAFT_FORMATS = frozenset({"pdf", "html", "docx"})


def is_draft(report: EngagementReport) -> bool:
    """Generated as a draft (watermarked): its saved request says so, in a
    format that carries the watermark. Older reports, saved before drafts
    existed, are not."""
    st = report.settings if isinstance(report.settings, dict) else {}
    return st.get("draft") is True and report.format in DRAFT_FORMATS


def _review_dict(rv) -> dict:
    return {"id": rv.id, "report_id": rv.report_id, "reviewer": rv.reviewer_id, "status": rv.status,
            "created_at": rv.created_at, "updated_at": rv.updated_at}


def to_response(report: EngagementReport, evidence: Evidence, current_id: Optional[str],
                reviews: Optional[list] = None, latest_issued_id: Optional[str] = None) -> dict:
    """The API shape (schemas.engagement_report.EngagementReportResponse).
    ``reviews``: the report's [(ReportReview, User)] (utils/report_review.
    reviews_of); ``latest_issued_id``: the engagement's latest issued report
    (the one draft open for review)."""
    from models.engagement_report import ISSUE_DRAFT
    is_issued_draft = report.issued_at is not None and report.issue_status == ISSUE_DRAFT
    return {
        "id": report.id,
        "engagement_id": report.engagement_id,
        "evidence_id": report.evidence_id,
        "source": getattr(report.source, "value", report.source),
        "format": report.format,
        "layout_id": report.layout_id,
        "layout_name": report.layout_name,
        "theme_id": report.theme_id,
        "theme_name": report.theme_name,
        "docx_template_id": report.docx_template_id,
        "docx_template_name": report.docx_template_name,
        "settings": report.settings if isinstance(report.settings, dict) else None,
        "label": report.label,
        "produced_in": report.produced_in,
        "is_pinned": bool(report.is_pinned),
        "is_current": report.id == current_id,
        "generated_by": report.created_by,
        "generated_at": report.created_at,
        "updated_at": report.updated_at,
        "filename": evidence.original_filename,
        "file_size": evidence.file_size,
        "mime_type": evidence.mime_type,
        "finding_count": len(report.finding_numbers) if isinstance(report.finding_numbers, dict) else None,
        "issued_at": report.issued_at,
        "issued_by": report.issued_by,
        "reference": report.reference,
        "version": report.version,
        "file_sha256": report.file_sha256,
        "draft": is_draft(report),
        "issue_status": report.issue_status if report.issued_at is not None else None,
        "approved_from_id": report.approved_from_id,
        "approvals": [{"reviewer": a.get("reviewer_id"), "name": a.get("name") or "", "at": a.get("at")}
                      for a in report.approvals if isinstance(a, dict)]
        if isinstance(report.approvals, list) else [],
        "reviews": [_review_dict(rv) for rv, _ in (reviews or [])] if is_issued_draft else [],
        "review_open": is_issued_draft and latest_issued_id == report.id,
    }


async def report_response(db: AsyncSession, report: EngagementReport) -> dict:
    """One report as the API answers it (its file, and whether it is current)."""
    from utils.report_review import latest_issued, reviews_of
    evidence = (await db.execute(select(Evidence).where(Evidence.id == report.evidence_id))).scalar_one()
    latest = await latest_issued(db, report.engagement_id)
    return to_response(report, evidence, await current_report_id(db, report.engagement_id),
                       (await reviews_of(db, [report.id]))[report.id], latest.id if latest else None)
