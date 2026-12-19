"""Engagement reports: the record behind a saved or uploaded report file.

Shared by the save-to-engagement route (routers/reports.py), the report
routes (routers/engagement_reports.py) and the engagement import. Helpers
here add / flush and leave the commit to the caller.
"""
from __future__ import annotations

import os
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


def to_response(report: EngagementReport, evidence: Evidence, current_id: Optional[str]) -> dict:
    """The API shape (schemas.engagement_report.EngagementReportResponse)."""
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
    }


async def report_response(db: AsyncSession, report: EngagementReport) -> dict:
    """One report as the API answers it (its file, and whether it is current)."""
    evidence = (await db.execute(select(Evidence).where(Evidence.id == report.evidence_id))).scalar_one()
    return to_response(report, evidence, await current_report_id(db, report.engagement_id))
