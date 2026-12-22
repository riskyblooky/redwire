"""Finding numbers that don't move: what a report printed, and fixing them
when it is issued.

A finding's report number (F03) is its place in the report's order
(utils/reports/content.py ``finding_numbers``) until a report holding it is
*issued*: then the number it printed becomes the finding's for good
(``Finding.report_number``). Later reports keep fixed numbers and give the
rest provisional ones after the engagement's highest
(``Engagement.last_report_number``), which the next issue fixes in turn.
Numbers are never reused: a deleted finding's number stays a gap.

``report_finding_numbers`` works out what a report generated with given
settings prints (saved with the report, ``EngagementReport.finding_numbers``);
``issue_report`` fixes them. Helpers flush and leave the commit to the
caller.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.engagement import Engagement
from models.engagement_report import EngagementReport, ReportSource
from models.finding import Finding

_JSON_FORMATS = ("json_zip", "json_layout_zip")


async def report_finding_numbers(db: AsyncSession, engagement: Engagement, config) -> dict[str, int]:
    """{finding id: number} for the findings a report generated now with
    ``config`` (a ReportConfiguration) prints, chosen exactly as
    /reports/generate chooses them: the engagement's findings minus excluded
    statuses and severities, the picked ones if a selection is given, and
    for a rendered format only those some finding block of the layout admits
    (the disclosure rule). A layout with no finding block (a letter, a
    count-only brief) prints counts of the findings but no finding and no
    number, so issuing it fixes none: ``{}``."""
    from models.report_layout import ReportSection
    from utils.reports import blocks
    from utils.reports.blocks.filters import admits_any
    from utils.reports.content import _v, finding_numbers, finding_sort_key, finding_status_group
    from utils.status_roles import finding_statuses

    fmt = getattr(config.report_format, "value", config.report_format)
    filters = None
    if fmt not in _JSON_FORMATS:
        rows = (await db.execute(
            select(ReportSection).where(ReportSection.report_layout_id == config.layout_id)
            .order_by(ReportSection.sort_order)
        )).scalars().all()
        filters = blocks.finding_block_options(blocks.specs(rows))
        if blocks.filters.count_only(filters):
            return {}
    q = select(Finding).where(Finding.engagement_id == engagement.id)
    if config.exclude_severities:
        q = q.where(Finding.severity.notin_(config.exclude_severities))
    statuses = await finding_statuses(db)
    if statuses.excluded:
        q = q.where(Finding.status.not_in(list(statuses.excluded)))
    findings = list((await db.execute(q)).scalars().all())
    if config.finding_ids is not None:
        chosen = set(config.finding_ids)
        findings = [f for f in findings if str(f.id) in chosen]
    if filters is not None:
        findings = [f for f in findings
                    if admits_any(filters, _v(f.severity).upper(), finding_status_group(f.status, statuses))]
    findings.sort(key=finding_sort_key)
    return finding_numbers(findings, engagement.last_report_number)


async def numbers_for_saved_report(db: AsyncSession, engagement: Engagement,
                                   settings: Optional[dict]) -> Optional[dict[str, int]]:
    """The numbers a saved report's stored settings print now, or None
    when it has no settings to go on."""
    if not isinstance(settings, dict):
        return None
    from schemas.report import ReportConfiguration
    try:
        config = ReportConfiguration.model_validate({**settings, "engagement_id": engagement.id})
    except ValueError:
        return None
    return await report_finding_numbers(db, engagement, config)


@dataclass
class IssueResult:
    fixed: int = 0   # numbers made permanent by this issue
    moved: int = 0   # of those, given the next free number instead of the printed one
    kept: int = 0    # already permanent
    recomputed: bool = False  # no numbers were saved with the report: worked out now


def _report_name(report: EngagementReport, filename: Optional[str]) -> str:
    return (report.label or filename or report.format or "report")[:255]


async def issue_report(db: AsyncSession, report: EngagementReport, user_id: str,
                       filename: Optional[str] = None) -> IssueResult:
    """Mark ``report`` issued and, for a generated report, fix the numbers
    it printed. Locks the engagement row so two issues at once number in
    turn. The caller checks it isn't issued already, and commits."""
    engagement = (await db.execute(
        select(Engagement).where(Engagement.id == report.engagement_id).with_for_update()
    )).scalar_one()
    now = datetime.utcnow()
    report.issued_at = now
    report.issued_by = user_id
    result = IssueResult()
    if report.source != ReportSource.GENERATED:
        await db.flush()
        return result

    mapping = report.finding_numbers if isinstance(report.finding_numbers, dict) else None
    if mapping is None:
        # Saved before reports recorded their numbers: what it prints today.
        mapping = await numbers_for_saved_report(db, engagement, report.settings) or {}
        report.finding_numbers = mapping
        result.recomputed = True
    mapping = {str(k): int(v) for k, v in mapping.items()
               if isinstance(v, int) and not isinstance(v, bool) and v > 0}

    highest = max(engagement.last_report_number or 0,
                  (await db.execute(select(func.max(Finding.report_number))
                                    .where(Finding.engagement_id == engagement.id))).scalar() or 0)
    findings = {f.id: f for f in (await db.execute(
        select(Finding).where(Finding.engagement_id == engagement.id, Finding.id.in_(list(mapping)))
    )).scalars().all()} if mapping else {}
    frozen_in = _report_name(report, filename)
    # In printed order, so numbers that have to move still follow it.
    for fid, printed in sorted(mapping.items(), key=lambda kv: (kv[1], kv[0])):
        f = findings.get(fid)
        if f is None:  # deleted since: its number stays a gap
            continue
        if f.report_number is not None:
            result.kept += 1
            continue
        if printed > highest:
            number = printed
        else:  # given out by another issue since this report was saved
            number = highest + 1
            result.moved += 1
        highest = number
        f.report_number = number
        f.report_number_frozen_at = now
        f.report_number_frozen_in = frozen_in
        result.fixed += 1
    # Every number the client saw is spent, even a deleted finding's.
    highest = max([highest, *mapping.values()])
    if highest:
        engagement.last_report_number = highest
    await db.flush()
    return result
