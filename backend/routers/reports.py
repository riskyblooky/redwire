import asyncio
from fastapi import APIRouter, Depends, HTTPException, status, Response, UploadFile, File, Form, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload
import json
import os
import zipfile
import tempfile
import logging
import traceback
from datetime import datetime

logger = logging.getLogger(__name__)


# GHSA-q8q6-22jx-7rjj: the aggregate evidence cap for JSON_ZIP /
# JSON_LAYOUT_ZIP exports is REPORT_EXPORT_MAX_EVIDENCE_BYTES in utils/uploads.
# It is a *policy* limit, not a *safety* one: the archive rolls to a
# tempfile above ``_ZIP_SPOOL_THRESHOLD`` and streams chunked from disk.

# In-memory threshold for ``SpooledTemporaryFile``. Archives smaller than
# this stay in memory (fast path for the common small-export case).
# Larger archives roll over to a real tempfile under ``/tmp`` and stream
# chunked from disk on the response side.
_ZIP_SPOOL_THRESHOLD = 10 * 1024 * 1024

# Per-read chunk size when streaming the archive back to the client.
# 64 KiB matches the chunking discipline in ``utils.uploads.read_upload_capped``.
_ZIP_STREAM_CHUNK = 64 * 1024


def _stream_spooled_zip(spooled: tempfile.SpooledTemporaryFile):
    """Generator that yields the archive in fixed-size chunks and closes
    the spooled tempfile when the iterator is exhausted (or cancelled).

    ``SpooledTemporaryFile`` deletes its on-disk backing file when
    ``close()`` is called, so cleanup is automatic — but the generator
    has to run to completion (or get GC'd) for that to fire. Streaming
    via a ``StreamingResponse`` does run it to completion in the normal
    case; the ``finally`` covers client-aborts the response."""
    try:
        while True:
            chunk = spooled.read(_ZIP_STREAM_CHUNK)
            if not chunk:
                break
            yield chunk
    finally:
        spooled.close()


def _safe_arcname(name: str) -> str:
    """GHSA-fwvp-qc8h-r5p4: reduce a stored filename to a basename suitable
    for use as a ZIP member name or manifest path. Strips any directory
    components (including Windows backslashes) and neutralises a residual
    ``..`` after the basename so an extractor can't write outside the
    chosen target directory.
    """
    cleaned = os.path.basename((name or "").replace("\\", "/"))
    cleaned = cleaned.replace("..", "_")
    return cleaned or "unnamed"


def _evidence_arcname(e) -> str:
    """Archive name for one evidence file. Prefixed with the start of its
    id so two files with the same name in one finding (or among the
    engagement's files) don't become duplicate ZIP entries."""
    return f"{str(e.id)[:8]}_{_safe_arcname(e.original_filename)}"

from database import get_db
from models.user import User
from models.engagement import Engagement
from models.finding import Finding
from models.evidence import Evidence
from models.testcase import TestCase
from models.cleanup_artifact import CleanupArtifact
from models.custom_field_definition import CustomFieldDefinition
from models.report_layout import ReportLayout, SectionType
from models.report_theme import ReportTheme
from models.marking_profile import MarkingProfile
from schemas.report import ReportConfiguration, ReportFormat
from schemas.report_content import MentionFigureResponse, MentionFindingResponse, MentionTargetsResponse
from auth.dependencies import get_current_user
from auth.rbac import require_engagement_perm
from models.permission import Permission
from utils.reports import MarkdownReportGenerator, HTMLReportGenerator, PagedReportGenerator
from utils.storage import storage_service
from utils.uploads import store_upload, content_disposition_attachment, read_upload_capped, sanitize_original_filename, MAX_EVIDENCE_BYTES, REPORT_EXPORT_MAX_EVIDENCE_BYTES

from schemas.report import ReportSigningKey, SavedReport, ReportPreflightRequest, ReportPreflight, PreflightStatusCount, PreflightWarning
from schemas.report import BlockPreviewRequest, BlockPreviewResponse
from schemas._field_limits import REPORT_LABEL
from sqlalchemy.exc import IntegrityError
from typing import Optional

# The generate request saved with a report (finding / test case id lists
# included), as JSON text.
REPORT_SETTINGS_MAX_CHARS = 256 * 1024

router = APIRouter(prefix="/reports", tags=["reports"])


# Rendering is CPU-bound (layout, image decoding) and the PDF/HTML
# generators fetch evidence images with blocking boto3 calls, so it runs in a
# thread rather than stalling every request on this worker. The semaphore
# bounds concurrent renders per worker: each can hold a whole report's
# images in memory, and the deploy target is a 4 GB VPS.
_RENDER_SLOTS = asyncio.Semaphore(max(1, int(os.getenv("REPORT_RENDER_CONCURRENCY", "2"))))


async def _render(generator):
    async with _RENDER_SLOTS:
        return await asyncio.to_thread(generator.generate)


async def _render_isolated(generator):
    """Renders that run in a child process (the paged PDF engine, Word):
    one at a time across every worker (utils/reports/render_slot.py). A
    request that can't get the slot in time gets 503 with Retry-After; a
    report the paged engine refuses as too large or too slow gets 422 with
    what to do about it. Anything else goes to the generic error path."""
    from utils.reports.isolated import RenderError
    from utils.reports.render_slot import SlotBusy, render_slot
    try:
        async with render_slot():
            return await asyncio.to_thread(generator.generate)
    except SlotBusy as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc),
                            headers={"Retry-After": str(exc.retry_after)})
    except RenderError as exc:
        from utils.reports.word.render import DocxRenderError
        if isinstance(exc, DocxRenderError):
            raise
        if exc.kind in ("too_large", "timeout", "memory"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message)
        logger.error("Paged PDF render failed (%s): %s", exc.kind, exc.message)
        raise


def _placeholder_section_titles(sections) -> list:
    """Titles of the layout's text sections that still hold template
    placeholder text (content.has_placeholder)."""
    from utils.reports.content import has_placeholder
    return [s.title or "Untitled section" for s in sections
            if getattr(s.section_type, "value", s.section_type) == SectionType.TEXT.value
            and has_placeholder(s.content)]


def _sha(content) -> str:
    from utils.reports.report_signing import sha256_hex
    return sha256_hex(content.encode("utf-8") if isinstance(content, str) else content)


@router.get("/signing-key", response_model=ReportSigningKey)
async def get_report_signing_key(current_user: User = Depends(get_current_user)):
    """The public key HTML reports are signed with (REPORT_SIGNING_KEY), for
    `scripts/verify_html_report.py`. 404 when signing isn't configured."""
    from utils.reports.report_signing import public_key_info
    info = public_key_info()
    if not info:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Report signing is not configured (REPORT_SIGNING_KEY).")
    return info

@router.post("/preflight", response_model=ReportPreflight)
async def report_preflight(
    body: ReportPreflightRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """What a report generated now with this layout and selection would hold:
    findings included and left out (by status), and content checks
    (placeholder text, Critical / High findings with no evidence, findings
    with no description or remediation, images that won't load, mentions of
    left-out findings, possible unredacted secrets: masked, never echoed).
    Uses the same rules as /generate."""
    from utils.reports.content import finding_numbers, finding_ref, finding_sort_key, has_placeholder, ref_width, _v
    from utils.status_roles import finding_statuses as _load_statuses

    engagement = (await db.execute(select(Engagement).where(Engagement.id == body.engagement_id))).scalar_one_or_none()
    if not engagement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")
    await require_engagement_perm(current_user, body.engagement_id, Permission.REPORT_GENERATE, db,
                                  action="generate reports")
    layout = (await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == body.layout_id, ReportLayout.engagement_id == body.engagement_id)
        .options(selectinload(ReportLayout.sections))
    )).scalar_one_or_none()
    if not layout:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report layout not found for this engagement")
    sections = sorted(layout.sections, key=lambda s: s.sort_order)
    # The disclosure rule (docs/report-engine-weasyprint.md 9.1): a finding
    # is in only if some finding block's filters admit it.
    from utils.reports import blocks as _blocks
    from utils.reports.blocks.filters import admits_any
    from utils.reports.content import finding_status_group
    finding_filters = _blocks.finding_block_options(_blocks.specs(sections))
    has_findings = bool(finding_filters)

    statuses = await _load_statuses(db)
    findings = list((await db.execute(
        select(Finding).where(Finding.engagement_id == body.engagement_id)
        .options(selectinload(Finding.evidence))
    )).scalars().all())

    chosen = set(body.finding_ids) if body.finding_ids is not None else None
    skip_sev = {str(x).upper() for x in body.exclude_severities}
    included, by_selection, by_layout = [], 0, 0
    excluded_counts: dict = {}
    # No findings block: the report names no finding, but counts every one
    # picked (utils/reports/blocks/filters.py, count_only).
    counted_counts: dict = {}
    for f in findings:
        if f.status in statuses.excluded:
            excluded_counts[f.status] = excluded_counts.get(f.status, 0) + 1
        elif _v(f.severity).upper() in skip_sev or (chosen is not None and str(f.id) not in chosen):
            by_selection += 1
        elif not has_findings:
            counted_counts[f.status] = counted_counts.get(f.status, 0) + 1
        elif not admits_any(finding_filters, _v(f.severity).upper(), finding_status_group(f.status, statuses)):
            by_layout += 1
        else:
            included.append(f)
    included.sort(key=finding_sort_key)

    def _counts(pairs):
        order = {k: i for i, k in enumerate(statuses.keys)}
        return [PreflightStatusCount(status=k or "", label=statuses.label(k), count=n)
                for k, n in sorted(pairs.items(), key=lambda kv: (order.get(kv[0], len(order)), kv[0] or ""))]

    included_counts: dict = {}
    for f in included:
        included_counts[f.status] = included_counts.get(f.status, 0) + 1

    # Text blocks with the text they print (a linked block: its library item's).
    from types import SimpleNamespace
    from models.report_content_item import ReportContentItem
    specs = _blocks.specs(sections)
    lib_ids = {sp.content_ref_id for sp in specs if sp.kind == "text" and sp.content_ref_id}
    lib = {r.id: r.content or "" for r in (await db.execute(
        select(ReportContentItem.id, ReportContentItem.content).where(ReportContentItem.id.in_(lib_ids))
    )).all()} if lib_ids else {}
    text_blocks = [SimpleNamespace(id=sp.section_id, title=sp.title,
                                   content=lib.get(sp.content_ref_id, sp.content) if sp.content_ref_id else sp.content)
                   for sp in specs if sp.kind == "text"]

    warnings = []
    for s in text_blocks:
        if has_placeholder(s.content):
            warnings.append(PreflightWarning(
                kind="placeholder", section_id=s.id,
                message=f"“{s.title or 'Untitled section'}” still has template placeholder text."))
    # The numbers the report will print (permanent ones kept; the rest
    # provisional after the engagement's highest), as content.py numbers them.
    numbers = finding_numbers(included, engagement.last_report_number)
    width = ref_width(numbers.values())
    new_numbers = sorted(numbers[f.id] for f in included if f.report_number is None)
    for f in included:
        ref, title = finding_ref(numbers[f.id], width), f.title or "Untitled"
        sev = _v(f.severity).upper()
        if sev in ("CRITICAL", "HIGH") and not any(e.include_in_report for e in (f.evidence or [])):
            warnings.append(PreflightWarning(
                kind="no_evidence", finding_id=f.id,
                message=f"{ref} {title}: {sev.title()} finding with no evidence in the report."))
        missing = [label for label, val in (("description", f.description), ("remediation", f.mitigations))
                   if not (val or "").strip()]
        if missing:
            warnings.append(PreflightWarning(
                kind="missing_fields", finding_id=f.id,
                message=f"{ref} {title}: no {' and no '.join(missing)}."))
    # Images that won't load, mentions of left-out findings, possible secrets.
    from utils.report_preflight import content_warnings
    included_ids = {f.id for f in included}
    # Figures the report prints: evidence images of included findings, when
    # some finding details block prints evidence (content.finding_content_plan).
    from utils.reports.content import finding_content_plan
    plan = finding_content_plan(specs)
    figures = {e.id for f in included for e in (f.evidence or [])
               if plan["evidence"] and e.include_in_report and (e.mime_type or "").lower().startswith("image/")}
    warnings += [PreflightWarning(**w) for w in await content_warnings(
        db, body.engagement_id, text_blocks,
        included, {f.id: finding_ref(numbers[f.id], width) for f in included},
        [f for f in findings if f.id not in included_ids], storage=storage_service,
        figures=figures, variable_values=await _preflight_variable_values(db, engagement))]
    # Blocks the chosen format (or, with none chosen, some format) leaves out.
    from utils.report_preflight import block_notes
    warnings += [PreflightWarning(**w) for w in block_notes(
        sections, body.report_format.value if body.report_format else None)]
    # A retest comparison with no issued report to compare with.
    from utils.report_preflight import retest_notes
    warnings += [PreflightWarning(**w) for w in await retest_notes(db, body.engagement_id, specs)]
    # A final copy that report review won't let be issued yet.
    if body.draft is False:
        from utils.engagement_reports import DRAFT_FORMATS
        if body.report_format is None or body.report_format.value in DRAFT_FORMATS:
            from utils.report_review import final_gate
            from utils.report_review import FINALIZE_REASON, can_finalize
            gate = await final_gate(db, body.engagement_id)
            if not gate.allowed:
                warnings.append(PreflightWarning(
                    kind="final_blocked",
                    message=f"This final copy can't be issued yet. {gate.reason} "
                            "Generate it as a draft (watermarked) to issue it for review."))
            elif not await can_finalize(current_user, body.engagement_id, db):
                warnings.append(PreflightWarning(
                    kind="final_blocked",
                    message=f"You can't issue this final copy yourself. {FINALIZE_REASON} "
                            "Generate it as a draft to issue it, or ask someone who has it."))
    # The PDF engine has a memory ceiling: warn when this report is near it.
    if body.report_format in (None, ReportFormat.PDF):
        from utils.report_preflight import size_warning
        w = size_warning(sections, included)
        if w:
            warnings.append(PreflightWarning(**w))

    return ReportPreflight(
        has_findings_section=has_findings, included=len(included),
        included_by_status=_counts(included_counts), excluded_by_status=_counts(excluded_counts),
        excluded_by_selection=by_selection, excluded_by_layout=by_layout,
        counted=sum(counted_counts.values()), counted_by_status=_counts(counted_counts), warnings=warnings,
        numbers_fixed=engagement.last_report_number is not None,
        numbers_permanent=len(included) - len(new_numbers), numbers_new=len(new_numbers),
        numbers_new_first=finding_ref(new_numbers[0], width) if new_numbers else None,
        numbers_new_last=finding_ref(new_numbers[-1], width) if new_numbers else None)


@router.get("/mention-targets", response_model=MentionTargetsResponse)
async def report_mention_targets(
    engagement_id: str = Query(..., max_length=64),
    layout_id: Optional[str] = Query(None, max_length=64),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """What a text block can mention (docs/report-engine-weasyprint.md 7.3):
    the engagement's findings with the reference a report with this layout
    prints (a frozen number once issued; None for a finding the layout or
    its status leaves out), and the evidence images it prints as figures.
    Needs finding_view on the engagement (figures: evidence_view too).
    Without ``layout_id`` (a layout not saved yet) every reportable finding
    counts as in."""
    from auth.rbac import has_engagement_perm
    from utils.reports import blocks as _blocks
    from utils.reports.blocks.filters import admits_any
    from utils.reports.content import (finding_content_plan, finding_ref, finding_numbers, finding_sort_key,
                                       finding_status_group, ref_width, _v)
    from utils.status_roles import finding_statuses as _load_statuses

    engagement = await db.get(Engagement, engagement_id)
    if not engagement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")
    await require_engagement_perm(current_user, engagement_id, Permission.FINDING_VIEW, db,
                                  action="view findings")
    finding_filters, evidence_shown = None, True
    if layout_id:
        layout = (await db.execute(
            select(ReportLayout).where(ReportLayout.id == layout_id, ReportLayout.engagement_id == engagement_id)
            .options(selectinload(ReportLayout.sections)))).scalar_one_or_none()
        if not layout:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail="Report layout not found for this engagement")
        specs = _blocks.specs(sorted(layout.sections, key=lambda x: x.sort_order))
        finding_filters = _blocks.finding_block_options(specs)
        evidence_shown = finding_content_plan(specs)["evidence"]
    statuses = await _load_statuses(db)
    findings = list((await db.execute(
        select(Finding).where(Finding.engagement_id == engagement_id).options(selectinload(Finding.evidence))
    )).scalars().all())
    included = [f for f in findings if f.status not in statuses.excluded and (
        finding_filters is None or admits_any(finding_filters, _v(f.severity).upper(),
                                              finding_status_group(f.status, statuses)))]
    included.sort(key=finding_sort_key)
    numbers = finding_numbers(included, engagement.last_report_number)
    width = ref_width(numbers.values())
    refs = {f.id: finding_ref(numbers[f.id], width) for f in included}
    rank = {f.id: i for i, f in enumerate(included)}
    ordered = sorted(findings, key=lambda f: (f.id not in rank, rank.get(f.id, 0), (f.title or "").lower()))
    out_findings = [MentionFindingResponse(id=f.id, title=f.title or "Untitled", severity=_v(f.severity).upper(),
                                           ref=refs.get(f.id)) for f in ordered]
    figures = []
    if evidence_shown and await has_engagement_perm(current_user, engagement_id, Permission.EVIDENCE_VIEW, db):
        for f in included:
            for e in (f.evidence or []):
                if e.include_in_report and (e.mime_type or "").lower().startswith("image/"):
                    figures.append(MentionFigureResponse(
                        id=e.id, finding_id=f.id, finding_ref=refs[f.id],
                        caption=e.description or "", filename=e.original_filename or ""))
    return MentionTargetsResponse(findings=out_findings, figures=figures)


async def _preflight_variable_values(db: AsyncSession, engagement) -> dict:
    """The report variables pre-flight can know before the report is built:
    the engagement's and its client's (``word/context.serialize_report``'s
    forms). The others (report reference, version, subtitle, marking) depend
    on the theme and the generate request: not checked here."""
    from models.client import Client
    from utils.reports.word.context import _long_date, _title, clean
    client = await db.get(Client, engagement.client_id) if engagement.client_id else None
    vals = {
        "engagement.name": clean(engagement.name), "engagement.client": clean(engagement.client_name),
        "engagement.type": _title(engagement.engagement_type),
        "engagement.start_date": _long_date(engagement.start_date),
        "engagement.end_date": _long_date(engagement.end_date),
        "client.name": clean(getattr(client, "name", None)) or clean(engagement.client_name),
        "client.contact_name": clean(getattr(client, "contact_name", None)),
    }
    return {k: (v or None) for k, v in vals.items()}


@router.post("/preview-block", response_model=BlockPreviewResponse)
async def preview_block(
    body: BlockPreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One block of a layout, rendered with the engagement's real data by the
    new PDF engine and returned as PNG page images (the first few pages; the
    first few findings / test cases / cleanup artifacts of a long block).
    The block is a saved section of the layout (``section_id``) or unsaved
    values (``block``, validated like a layout save). Needs report_generate
    on the engagement. One preview at a time per worker, shared with the
    theme preview: a request that waits too long gets 503 with Retry-After."""
    import base64
    from types import SimpleNamespace
    from utils.reports.isolated import RenderError
    from utils.reports.block_preview import PREVIEW_LIMIT_ITEMS, render_block_preview
    from utils.reports import preview_lock as _pl
    from routers.report_layouts import normalise_sections

    engagement = (await db.execute(select(Engagement).where(Engagement.id == body.engagement_id))).scalar_one_or_none()
    if not engagement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")
    await require_engagement_perm(current_user, body.engagement_id, Permission.REPORT_GENERATE, db,
                                  action="generate reports")
    layout = (await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == body.layout_id, ReportLayout.engagement_id == body.engagement_id)
        .options(selectinload(ReportLayout.sections))
    )).scalar_one_or_none()
    if not layout:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report layout not found for this engagement")
    if body.section_id:
        section = next((s for s in layout.sections if s.id == body.section_id), None)
        if section is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report section not found in this layout")
    else:
        d = (await normalise_sections(db, [{**body.block.model_dump(), "sort_order": 0}]))[0]
        section = SimpleNamespace(**{**d, "id": None})

    config = ReportConfiguration(engagement_id=body.engagement_id, layout_id=body.layout_id,
                                 report_format=ReportFormat.PDF, theme_id=body.theme_id,
                                 marking_profile_id=body.marking_profile_id, draft=False)
    generator = await _do_generate_report(config, db, current_user, preview_sections=[section])

    lock = _pl.preview_lock()
    try:
        await asyncio.wait_for(lock.acquire(), timeout=_pl.PREVIEW_WAIT_S)
    except asyncio.TimeoutError:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Another preview is being built. Try again in a moment.",
                            headers={"Retry-After": "3"})
    try:
        result = await asyncio.to_thread(render_block_preview, generator)
    except RenderError as exc:
        logger.warning("block preview failed (%s): %s", exc.kind, exc.message)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="The preview could not be built for this block.")
    finally:
        lock.release()

    pages = [{"number": p["number"], "width": p["width"], "height": p["height"],
              "image": "data:image/png;base64," + base64.b64encode(p["png"]).decode("ascii")}
             for p in result["pages"]]
    return BlockPreviewResponse(pages=pages, page_count=result["page_count"], render_ms=result["render_ms"],
                                limit_items=PREVIEW_LIMIT_ITEMS)


@router.post("/generate", response_class=Response, responses={200: {"content": {
    "application/pdf": {}, "text/markdown": {}, "text/html": {}, "application/zip": {},
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": {},
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}},
    "description": "The report in the requested format (a zip for JSON layout exports)"}})
async def generate_report(
    config: ReportConfiguration,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Generate a report based on the selected layout and theme."""
    try:
        return await _do_generate_report(config, db, current_user)
    except HTTPException:
        raise
    except Exception as e:
        # Don't leak the underlying exception text in the HTTP response —
        # it was an error oracle in GHSA-vm9w-7vpv-2jpm (open/closed/non-image
        # distinction → port scan + filesystem enumeration). The traceback
        # stays in server logs for operators to investigate.
        logger.error(f"Report generation failed: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Report generation failed. Check server logs for details.",
        )


async def _do_generate_report(
    config: ReportConfiguration,
    db: AsyncSession,
    current_user: User,
    *,
    preview_sections: Optional[list] = None,
):
    """Build the report ``config`` asks for and return it. With
    ``preview_sections`` (the block preview): the layout's sections are
    replaced by those, nothing is logged or announced, and the PagedReportGenerator is returned
    unrendered for ``utils/reports/block_preview.py`` to render."""

    # 1. Fetch Engagement
    result = await db.execute(
        select(Engagement)
        .where(Engagement.id == config.engagement_id)
        .options(selectinload(Engagement.assigned_users))
    )
    engagement = result.scalar_one_or_none()

    if not engagement:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Engagement not found"
        )

    # Check permissions
    await require_engagement_perm(current_user, config.engagement_id, Permission.REPORT_GENERATE, db, action="generate reports")

    # 2. Fetch Layout with sections
    layout_result = await db.execute(
        select(ReportLayout)
        .where(ReportLayout.id == config.layout_id, ReportLayout.engagement_id == config.engagement_id)
        .options(selectinload(ReportLayout.sections))
    )
    layout = layout_result.scalar_one_or_none()
    if not layout:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report layout not found for this engagement"
        )

    # Sort sections by sort_order
    sections = (list(preview_sections) if preview_sections is not None
                else sorted(layout.sections, key=lambda s: s.sort_order))

    # 3. Fetch Theme — three-stage resolution (GHSA-3m9c-7f84-9cm2 follow-up):
    #    (a) explicit theme_id from the request
    #    (b) any user-marked default (is_default=True)
    #    (c) the seeded system theme (is_system=True) as an ultimate
    #        fallback so an admin who deleted the current default doesn't
    #        break every subsequent report generation. Delete guard in
    #        routers/report_themes.py prevents deleting the system row,
    #        but this belt-and-suspenders keeps the report generators working
    #        even if the row goes missing (drift, hand-edited DB, etc.).
    theme = None
    if config.theme_id:
        theme_result = await db.execute(
            select(ReportTheme).where(ReportTheme.id == config.theme_id)
        )
        theme = theme_result.scalar_one_or_none()
    if not theme:
        default_result = await db.execute(
            select(ReportTheme).where(ReportTheme.is_default == True)
        )
        theme = default_result.scalar_one_or_none()
    if not theme:
        system_result = await db.execute(
            select(ReportTheme).where(ReportTheme.is_system == True).order_by(ReportTheme.id).limit(1)
        )
        theme = system_result.scalar_one_or_none()

    # 3b. Resolve the marking profile: explicit config → engagement's profile →
    # None. Marking is OPT-IN: with no profile selected, no markings render.
    marking_profile = None
    chosen_profile_id = config.marking_profile_id or engagement.marking_profile_id
    if chosen_profile_id:
        mp_result = await db.execute(
            select(MarkingProfile).where(MarkingProfile.id == chosen_profile_id)
        )
        marking_profile = mp_result.scalar_one_or_none()

    # 4. Fetch Findings
    findings_query = (
        select(Finding)
        .where(Finding.engagement_id == config.engagement_id)
        .options(
            selectinload(Finding.assets),
            selectinload(Finding.evidence),
            selectinload(Finding.tags),
            selectinload(Finding.testcases),
            selectinload(Finding.vault_items),
        )
    )
    if config.exclude_severities:
        findings_query = findings_query.where(Finding.severity.notin_(config.exclude_severities))
    # Statuses with the 'excluded' role (Withdrawn) never appear in a report.
    from utils.status_roles import finding_statuses as _load_statuses
    statuses = await _load_statuses(db)
    from utils.status_roles import detection_results as _load_detection
    detection = await _load_detection(db)
    if statuses.excluded:
        findings_query = findings_query.where(Finding.status.not_in(list(statuses.excluded)))
    findings_result = await db.execute(findings_query.order_by(Finding.created_at, Finding.id))
    findings = list(findings_result.scalars().all())
    if config.finding_ids is not None:
        finding_id_set = set(config.finding_ids)
        findings = [f for f in findings if str(f.id) in finding_id_set]
    # The report's order (most severe, highest score, oldest, id), so every
    # format and the JSON export list findings the same way every time.
    from utils.reports.content import finding_sort_key
    findings.sort(key=finding_sort_key)

    # 4b. Report-visible finding custom fields (show_in_report only). Passed
    # into the generators so per-finding cards render them; DB-free generators
    # get the definitions precomputed here, matching the theme/profile pattern.
    finding_cf_result = await db.execute(
        select(CustomFieldDefinition)
        .where(
            CustomFieldDefinition.entity_type == "finding",
            CustomFieldDefinition.show_in_report == True,  # noqa: E712
            CustomFieldDefinition.is_active == True,  # noqa: E712
        )
        .order_by(CustomFieldDefinition.position)
    )
    finding_custom_fields = list(finding_cf_result.scalars().all())

    # 5. Fetch Test Cases
    testcases_result = await db.execute(
        select(TestCase)
        .where(TestCase.engagement_id == config.engagement_id)
        .options(
            selectinload(TestCase.tags),
            selectinload(TestCase.findings),
            selectinload(TestCase.assets),
            selectinload(TestCase.vault_items),
        )
        .order_by(TestCase.category, TestCase.title)
    )
    testcases = list(testcases_result.scalars().all())
    if config.testcase_ids is not None:
        testcase_id_set = set(config.testcase_ids)
        testcases = [tc for tc in testcases if str(tc.id) in testcase_id_set]

    # 6. Fetch Cleanup Artifacts
    cleanup_result = await db.execute(
        select(CleanupArtifact)
        .where(CleanupArtifact.engagement_id == config.engagement_id)
        # The generators read both (the cleanup table's linked asset and finding).
        .options(selectinload(CleanupArtifact.assets), selectinload(CleanupArtifact.findings))
        .order_by(CleanupArtifact.title)
    )
    cleanup_artifacts = list(cleanup_result.scalars().all())
    if config.cleanup_ids is not None:
        cleanup_id_set = set(config.cleanup_ids)
        cleanup_artifacts = [ca for ca in cleanup_artifacts if str(ca.id) in cleanup_id_set]

    # 6c. Attack-chain edges (operator-authored ChainLink "led_to" edges over
    # testcases / findings / vault items). Passed to the PDF and interactive
    # HTML graph builders so the report's attack paths reflect the operator's
    # causal chain when present — the generators fall back to the existing
    # association-derived subgraph for any finding with no chain edges. Loaded
    # once here (the generators are DB-free), normalized to plain dicts so they
    # don't stay coupled to the ORM session. Vault items aren't otherwise in
    # the report, so we also load the name/type of the ones a chain touches
    # (mirrors routers/attack_graph.get_attack_graph).
    from models.chain_link import ChainLink
    from models.vault import VaultItem
    chain_rows = list((await db.execute(
        select(ChainLink).where(ChainLink.engagement_id == config.engagement_id)
    )).scalars().all())
    chain_edges = [
        {
            "source_type": cl.source_type, "source_id": cl.source_id,
            "target_type": cl.target_type, "target_id": cl.target_id,
            "note": cl.note,
        }
        for cl in chain_rows
    ]
    chain_vault_ids = set()
    for cl in chain_rows:
        if cl.source_type == "vault_item":
            chain_vault_ids.add(cl.source_id)
        if cl.target_type == "vault_item":
            chain_vault_ids.add(cl.target_id)
    chain_vault_items = {}
    if chain_vault_ids:
        vault_res = await db.execute(
            select(VaultItem.id, VaultItem.name, VaultItem.item_type)
            .where(VaultItem.id.in_(chain_vault_ids),
                   VaultItem.engagement_id == config.engagement_id)
        )
        chain_vault_items = {
            row.id: {"name": row.name, "item_type": row.item_type}
            for row in vault_res.all()
        }

    # 6b. Marking enforcement lint (WARN / BLOCK). Only meaningful when a
    # profile with levels is in effect.
    marking_warning_headers = {}
    if marking_profile and (marking_profile.levels or []) and preview_sections is None:
        from utils.marking import MarkingEngine, lint_marking
        engine = MarkingEngine(marking_profile, engagement)
        enforcement = getattr(marking_profile.enforcement, 'value', marking_profile.enforcement)
        if enforcement in ('WARN', 'BLOCK'):
            tc_evidence = None
            if testcases:
                from utils.reports.block_inputs import _testcase_evidence
                tc_evidence = await _testcase_evidence(db, config.engagement_id)
            blocking, warnings = lint_marking(engine, sections, findings, testcases, cleanup_artifacts,
                                              testcase_evidence=tc_evidence)
            if enforcement == 'BLOCK' and blocking:
                logger.info(f"Report generation blocked by marking enforcement: {len(blocking)} unmarked portion(s)")
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Marking enforcement is set to BLOCK and {len(blocking)} portion(s) have no "
                        f"classification (no explicit mark and no engagement default) or one this marking "
                        f"profile doesn't define. Set an engagement default classification or mark these "
                        f"items with a level from the profile: " + "; ".join(blocking[:15])
                        + ("…" if len(blocking) > 15 else "")
                    ),
                )
            # WARN (or BLOCK with no blockers): surface inherited-default count.
            warn_count = len(warnings) + (len(blocking) if enforcement == 'WARN' else 0)
            if warn_count:
                marking_warning_headers["X-Marking-Warnings"] = str(warn_count)

    # 6d. Things the author should know before this goes out (X-Report-Warning,
    # shown as a toast): template placeholder text left in a text section.
    report_warnings = []
    placeholder_titles = _placeholder_section_titles(sections)
    if placeholder_titles:
        report_warnings.append(
            f"Placeholder text is still in {len(placeholder_titles)} section"
            f"{'s' if len(placeholder_titles) != 1 else ''} ({', '.join(placeholder_titles[:5])}"
            f"{'…' if len(placeholder_titles) > 5 else ''}). Replace it before sending the report.")

    def _warning_headers():
        if not report_warnings:
            return {}
        # Header values are latin-1; keep them ASCII.
        return {"X-Report-Warning": " ".join(report_warnings).replace("…", "...")
                .encode("ascii", "replace").decode()}

    # 7. Generate Report
    # Reference / version: the request's, else the theme's (deprecated
    # there); printed by every format and part of the file name.
    from utils.engagement_reports import report_filename, report_identity
    report_ref, report_ver = report_identity(config, theme)

    def _filename(ext: str, kind: str = "Report") -> str:
        return report_filename(engagement, report_ref, report_ver, ext, kind)

    # Pre-fetch markdown-image rows for this engagement so the PDF
    # generator can resolve inline `<img src="/api/markdown-images/...">`
    # references to object-store keys without further DB access.
    from models.markdown_image import MarkdownImage
    md_img_result = await db.execute(
        # Library images too: findings created from templates carry them.
        select(MarkdownImage).where(
            (MarkdownImage.engagement_id == engagement.id) | (MarkdownImage.scope == "library")
        )
    )
    markdown_image_map = {
        row.id: {
            "storage_key": row.storage_key,
            "content_type": row.content_type,
            # The new PDF's alt text for an image its author left undescribed.
            "filename": row.original_filename,
        }
        for row in md_img_result.scalars().all()
    }

    # What the layout's blocks need beyond the three lists (library text,
    # assets, team, issued reports, layout settings): every format gets it.
    from utils.reports.block_inputs import load_block_inputs
    block_inputs = await load_block_inputs(db, engagement, layout, sections)
    if preview_sections is not None:
        # A previewed block shows what the whole report holds: its finding
        # numbers, counts and mention targets come from the layout (with the
        # previewed version of the block in place of its saved one).
        ids = {getattr(s, "id", None) for s in preview_sections} - {None}
        block_inputs["context_sections"] = (
            [s for s in sorted(layout.sections, key=lambda s: s.sort_order) if s.id not in ids]
            + list(preview_sections))

    # Lifecycle hook — plugins react to a completed report (push it to a
    # document store, notify a channel...). Fired after the report has
    # rendered, just before it's returned; it used to fire before rendering,
    # so a report that then failed (or was refused as too large) was still
    # announced as generated. The payload omits the bytes, which can be huge.
    async def _announce_generated(content=None, report_id=None):
        # Audit trail: who pulled which report out of the engagement, and the
        # SHA-256 of what they got, so a copy can be checked against it later.
        from utils.collaboration import create_activity_log
        digest = ""
        if content is not None:
            from utils.reports.report_signing import sha256_hex
            raw = content.encode("utf-8") if isinstance(content, str) else content
            digest = f" · SHA-256 {sha256_hex(raw)}"
        if report_id:
            digest += f" · report id {report_id}"
        await create_activity_log(
            db,
            engagement_id=engagement.id,
            user_id=current_user.id,
            action="generated_report",
            resource_type="report",
            resource_id=layout.id,
            resource_name=getattr(layout, "name", None),
            details=f"Generated {config.report_format.value} report ({len(findings)} findings){digest}",
        )
        try:
            from utils.event_bus import event_bus
            await event_bus.emit("report.generated", {
                "engagement_id": engagement.id,
                "engagement_name": engagement.name,
                "user_id": current_user.id,
                "layout_id": layout.id,
                "layout_name": getattr(layout, "name", None),
                "theme_id": theme.id if theme else None,
                "marking_profile_id": chosen_profile_id,
                "format": config.report_format.value,
                "finding_count": len(findings),
            })
        except Exception as _e:
            logger.warning("report.generated event emit error (non-fatal): %s", _e)

    # Draft or Final, as the document says it (report.status, the cover,
    # document control): the draft option, for the formats that print it.
    from utils.engagement_reports import DRAFT_FORMATS
    doc_draft = bool(config.draft) and config.report_format.value in DRAFT_FORMATS

    if config.report_format == ReportFormat.PDF:
        if config.pdf_engine == "reportlab" and preview_sections is None:
            # The Classic engine is gone (2.9): an old script or saved
            # setting that still asks for it gets the PDF engine, and is told.
            report_warnings.append("The Classic PDF engine was removed in RedWire 2.9; this report was built "
                                   "with the PDF engine. Stop sending pdf_engine.")
        generator = PagedReportGenerator(engagement, sections, findings, testcases, cleanup_artifacts, theme, storage=storage_service, markdown_image_map=markdown_image_map, marking_profile=marking_profile, finding_custom_fields=finding_custom_fields, chain_edges=chain_edges, chain_vault_items=chain_vault_items, finding_statuses=statuses, detection_results=detection, layout_name=getattr(layout, "name", None), block_inputs=block_inputs)
        # PDF Author metadata: who generated it (was "(anonymous)").
        generator.author = current_user.full_name or current_user.username
        generator.draft = config.draft
        # Write-only: used to encrypt this file, never stored or logged.
        generator.pdf_password = config.pdf_password.get_secret_value() if config.pdf_password else None
        generator.doc.use_report_identity(config.reference, config.version, draft=doc_draft)
        if preview_sections is not None:
            # The author's preview: an unknown or empty variable stays as
            # typed so it shows (the generated document prints nothing).
            generator.doc.show_unresolved = True
            generator.doc.resolve_variables()
            return generator
        pdf_content = await _render_isolated(generator)
        if generator.result.get("dropped"):
            n = len(generator.result["dropped"])
            report_warnings.append(f"{n} image{'s' if n != 1 else ''} could not be read and "
                                   f"{'were' if n != 1 else 'was'} left out (caption only).")
        report_warnings.extend(generator.result.get("notes") or [])
        await _announce_generated(pdf_content)
        filename = _filename("pdf")
        return Response(
            content=pdf_content,
            media_type="application/pdf",
            headers={"Content-Disposition": content_disposition_attachment(filename),
                     "X-Report-SHA256": _sha(pdf_content),
                     **marking_warning_headers, **_warning_headers()}
        )

    elif config.report_format == ReportFormat.MARKDOWN:
        generator = MarkdownReportGenerator(engagement, sections, findings, testcases, cleanup_artifacts, theme, finding_custom_fields=finding_custom_fields, marking_profile=marking_profile, finding_statuses=statuses, detection_results=detection, block_inputs=block_inputs)
        generator.doc.use_report_identity(config.reference, config.version, draft=doc_draft)
        md_content = await _render(generator)
        await _announce_generated(md_content)
        filename = _filename("md")
        return Response(
            content=md_content,
            media_type="text/markdown",
            headers={"Content-Disposition": content_disposition_attachment(filename),
                     "X-Report-SHA256": _sha(md_content), **marking_warning_headers, **_warning_headers()}
        )

    elif config.report_format == ReportFormat.HTML:
        generator = HTMLReportGenerator(engagement, sections, findings, testcases, cleanup_artifacts, theme, storage=storage_service, markdown_image_map=markdown_image_map, marking_profile=marking_profile, finding_custom_fields=finding_custom_fields, chain_edges=chain_edges, chain_vault_items=chain_vault_items, finding_statuses=statuses, detection_results=detection, layout_name=getattr(layout, "name", None), block_inputs=block_inputs)
        generator.draft = config.draft
        generator.doc.use_report_identity(config.reference, config.version, draft=doc_draft)
        html_content = await _render(generator)
        await _announce_generated(html_content, generator.manifest["report_id"])
        filename = _filename("html")
        return Response(
            content=html_content,
            media_type="text/html",
            headers={"Content-Disposition": content_disposition_attachment(filename),
                     "X-Report-SHA256": generator.file_sha256,
                     "X-Report-Id": generator.manifest["report_id"], **marking_warning_headers,
                     **_warning_headers()}
        )

    elif config.report_format == ReportFormat.DOCX:
        # Template: the one asked for, else the default, else the built-in
        # starter (empty bytes → the generator loads it).
        from models.report_docx_template import ReportDocxTemplate
        from models.client import Client
        from utils.reports.word.generator import DocxReportGenerator
        from utils.reports.word.render import DocxRenderError
        from utils.uploads import DOCX_MIME
        tpl_row = None
        if config.docx_template_id:
            tpl_row = (await db.execute(select(ReportDocxTemplate).where(
                ReportDocxTemplate.id == config.docx_template_id))).scalar_one_or_none()
            # Another client's template is refused like a missing one, unless
            # the caller may see that client (or manages the library): its
            # name and letterhead would print in this report.
            if tpl_row and tpl_row.client_id and tpl_row.client_id != engagement.client_id:
                from routers.report_docx_templates import _client_shown, _sees_hidden_rows, _visible_clients
                if not _client_shown(tpl_row.client_id, await _visible_clients(current_user, db)) \
                        and not await _sees_hidden_rows(current_user, db):
                    tpl_row = None
            if not tpl_row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Word template not found")
        else:
            tpl_row = (await db.execute(select(ReportDocxTemplate).where(
                ReportDocxTemplate.is_default.is_(True)))).scalar_one_or_none()
        template_bytes = b""
        if tpl_row:
            try:
                template_bytes = await storage_service.download_file(tpl_row.storage_key)
            except Exception:
                logger.exception("Word template %s: file missing from the object store", tpl_row.id)
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                    detail="The Word template's file is missing from storage")
        # A marking profile applies but the template prints no marking field:
        # the report comes out unmarked, so say so (X-Report-Warning).
        if marking_profile and (marking_profile.levels or []):
            from utils.reports.word.validate import template_has_marking_fields
            if not await asyncio.to_thread(template_has_marking_fields, template_bytes):
                which = f"The Word template '{tpl_row.name}'" if tpl_row else "The Word template"
                report_warnings.insert(0,
                    f"{which} prints no classification markings (no marking.* or .mark field), so this "
                    "report is unmarked although a marking profile applies.")
        # The layout has blocks Word prints as a section body (key facts,
        # detection results ...) but the template prints no body: say which
        # are left out (the starter prints them).
        from utils.reports import blocks as _blocks
        from utils.reports.portable import TEMPLATE_KINDS
        body_blocks = [sp for sp in _blocks.specs(sections)
                       if sp.kind not in TEMPLATE_KINDS and "docx" in _blocks.get(sp.kind).formats_of(sp.options)]
        if body_blocks:
            from utils.reports.word.validate import template_prints_block_bodies
            if not await asyncio.to_thread(template_prints_block_bodies, template_bytes):
                which = f"The Word template '{tpl_row.name}'" if tpl_row else "The Word template"
                names = ", ".join(sp.title or _blocks.get(sp.kind).label for sp in body_blocks[:6])
                report_warnings.append(
                    f"{which} prints no block bodies (sections[].body), so these blocks are left out: {names}"
                    f"{' …' if len(body_blocks) > 6 else ''}. Add {{{{p s.body }}}} for BLOCK sections, "
                    "as the starter template does.")
        client_row = None
        if engagement.client_id:
            client_row = (await db.execute(select(Client).where(Client.id == engagement.client_id))).scalar_one_or_none()
        generator = DocxReportGenerator(
            engagement, sections, findings, testcases, cleanup_artifacts, theme, storage=storage_service,
            markdown_image_map=markdown_image_map, marking_profile=marking_profile,
            finding_custom_fields=finding_custom_fields, finding_statuses=statuses, detection_results=detection,
            layout_name=getattr(layout, "name", None), client=client_row, template_bytes=template_bytes,
            block_inputs=block_inputs, chain_edges=chain_edges, chain_vault_items=chain_vault_items)
        generator.draft = config.draft
        generator.doc.use_report_identity(config.reference, config.version, draft=doc_draft)
        try:
            # The Word render runs in a child process like the new PDF
            # engine's, so it takes the same cluster-wide slot.
            docx_content = await _render_isolated(generator)
        except DocxRenderError as exc:
            if exc.kind == "internal":
                raise
            # The template's own problem (a bad variable, a loop that ran
            # too long): the author's message, not a server error.
            which = f"“{tpl_row.name}”" if tpl_row else "the starter template"
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail=f"The Word template {which} could not be rendered: {exc.message}")
        await _announce_generated(docx_content)
        filename = _filename("docx")
        return Response(
            content=docx_content,
            media_type=DOCX_MIME,
            headers={"Content-Disposition": content_disposition_attachment(filename),
                     "X-Report-SHA256": _sha(docx_content), **marking_warning_headers,
                     **_warning_headers()}
        )

    elif config.report_format == ReportFormat.XLSX:
        # Findings spreadsheet: the same findings, order and numbers as the
        # rendered formats (shared content model), one row each.
        from utils.reports.xlsx_report import FindingsSpreadsheetError, XLSXReportGenerator
        from utils.uploads import XLSX_MIME
        generator = XLSXReportGenerator(
            engagement, sections, findings, testcases, cleanup_artifacts, theme,
            marking_profile=marking_profile, finding_custom_fields=finding_custom_fields,
            finding_statuses=statuses, detection_results=detection, block_inputs=block_inputs)
        generator.author = current_user.full_name or current_user.username
        generator.doc.use_report_identity(config.reference, config.version, draft=doc_draft)
        try:
            xlsx_content = await _render(generator)
        except FindingsSpreadsheetError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
        await _announce_generated(xlsx_content)
        return Response(
            content=xlsx_content,
            media_type=XLSX_MIME,
            headers={"Content-Disposition": content_disposition_attachment(_filename("xlsx", "Findings")),
                     "X-Report-SHA256": _sha(xlsx_content), **marking_warning_headers}
        )

    elif config.report_format in (ReportFormat.JSON_ZIP, ReportFormat.JSON_LAYOUT_ZIP):
        # Also fetch standalone engagement evidence (not tied to a finding)
        standalone_evidence_result = await db.execute(
            select(Evidence)
            .where(Evidence.engagement_id == config.engagement_id, Evidence.finding_id == None)
        )
        standalone_evidence = list(standalone_evidence_result.scalars().all())

        # Classification of each exported item, resolved exactly as the
        # rendered formats do (explicit → engagement default, clamped to the
        # ceiling; evidence inherits its finding), plus the banner rolled up
        # from everything included. None everywhere when no profile applies.
        from utils.marking import MarkingEngine
        mark_engine = (MarkingEngine(marking_profile, engagement)
                       if marking_profile and (marking_profile.levels or []) else None)
        exported_levels = []

        def _cls(entity, parent=None):
            if not mark_engine:
                return None
            if getattr(entity, "classification_level", None):
                level, suffix = mark_engine.resolve(entity.classification_level,
                                                    getattr(entity, "classification_suffix", None))
            elif parent:
                level, suffix = parent["level"], parent["suffix"]
            else:
                level, suffix = mark_engine.resolve(None, None)
            if not level:
                return None
            exported_levels.append(level)
            return {"level": level, "suffix": suffix,
                    "portion_mark": mark_engine.portion_mark(level, suffix) or None}

        finding_cls = {f.id: _cls(f) for f in findings}
        from utils.reports.content import finding_refs
        json_refs = finding_refs(findings, engagement.last_report_number)

        # Build structured export data
        export_data = {
            "exported_at": datetime.utcnow().isoformat() + "Z",
            # The report's reference / version (the request's, else the theme's).
            "reference": report_ref,
            "version": report_ver,
            "engagement": {
                "id": engagement.id,
                "name": engagement.name,
                "client_name": engagement.client_name,
                "engagement_type": engagement.engagement_type,
                "status": engagement.status.value if engagement.status else None,
                "description": engagement.description,
                "scope": engagement.scope,
                "objectives": engagement.objectives,
                "start_date": engagement.start_date.isoformat() if engagement.start_date else None,
                "end_date": engagement.end_date.isoformat() if engagement.end_date else None,
                "created_at": engagement.created_at.isoformat() if engagement.created_at else None,
                "updated_at": engagement.updated_at.isoformat() if engagement.updated_at else None,
            },
            "findings": [
                {
                    "id": f.id,
                    # The report number (F03): permanent once a report holding
                    # it was issued, else provisional (content.finding_refs).
                    "ref": json_refs[f.id],
                    "title": f.title,
                    "severity": f.severity.value if f.severity else None,
                    "status": f.status or None,
                    "status_label": statuses.report_label(f.status),
                    "category": f.category,
                    "classification": finding_cls[f.id],
                    "custom_fields": f.custom_fields or {},
                    "description": f.description,
                    "impact": f.impact,
                    "technical_details": f.technical_details,
                    "steps_to_reproduce": f.steps_to_reproduce,
                    "mitigations": f.mitigations,
                    "fix_verification": f.fix_verification,
                    "references": f.references,
                    "cvss_score": f.cvss_score,
                    "cvss_vector": f.cvss_vector,
                    "score_model": f.score_model,
                    "score_inputs": f.score_inputs,
                    "created_at": f.created_at.isoformat() if f.created_at else None,
                    "updated_at": f.updated_at.isoformat() if f.updated_at else None,
                    "tags": [{"id": t.id, "name": t.name, "color": t.color} for t in (f.tags or [])],
                    "assets": [{"id": a.id, "name": a.name, "identifier": a.identifier} for a in (f.assets or [])],
                    "testcases": [{"id": tc.id, "title": tc.title} for tc in (f.testcases or [])],
                    "vault_items": [{"id": v.id, "name": v.name, "item_type": v.item_type} for v in (f.vault_items or [])],
                    "evidence": [
                        {
                            "id": e.id,
                            "original_filename": e.original_filename,
                            "mime_type": e.mime_type,
                            "file_size": e.file_size,
                            "description": e.description,
                            "include_in_report": e.include_in_report,
                            "classification": _cls(e, finding_cls[f.id]),
                            "attachment_path": f"attachments/findings/{f.id}/{_evidence_arcname(e)}" if e.include_in_report else None,
                        }
                        for e in (f.evidence or [])
                    ],
                }
                for f in findings
            ],
            "testcases": [
                {
                    "id": tc.id,
                    "parent_id": tc.parent_id,
                    "title": tc.title,
                    "category": tc.category,
                    "classification": _cls(tc),
                    "description": tc.description,
                    "steps": tc.steps,
                    "expected_result": tc.expected_result,
                    "actual_result": tc.actual_result,
                    "is_executed": tc.is_executed,
                    "is_successful": tc.is_successful,
                    "notes": tc.notes,
                    "created_at": tc.created_at.isoformat() if tc.created_at else None,
                    "updated_at": tc.updated_at.isoformat() if tc.updated_at else None,
                    "tags": [{"id": t.id, "name": t.name, "color": t.color} for t in (tc.tags or [])],
                    "findings": [{"id": fn.id, "title": fn.title, "severity": fn.severity.value if fn.severity else None} for fn in (tc.findings or [])],
                    "assets": [{"id": a.id, "name": a.name, "identifier": a.identifier} for a in (tc.assets or [])],
                    "vault_items": [{"id": v.id, "name": v.name, "item_type": v.item_type} for v in (tc.vault_items or [])],
                }
                for tc in testcases
            ],
            "cleanup_artifacts": [
                {
                    "id": ca.id,
                    "title": ca.title,
                    "artifact_type": ca.artifact_type,
                    "classification": _cls(ca),
                    "status": ca.status.value if ca.status else None,
                    "location": ca.location,
                    "description": ca.description,
                    "cleanup_notes": ca.cleanup_notes,
                    "cleaned_at": ca.cleaned_at.isoformat() if ca.cleaned_at else None,
                    "created_at": ca.created_at.isoformat() if ca.created_at else None,
                    "assets": [{"id": a.id, "name": a.name, "identifier": a.identifier} for a in (ca.assets or [])],
                }
                for ca in cleanup_artifacts
            ],
            "standalone_evidence": [
                {
                    "id": e.id,
                    "original_filename": e.original_filename,
                    "mime_type": e.mime_type,
                    "file_size": e.file_size,
                    "description": e.description,
                    "include_in_report": e.include_in_report,
                    "classification": _cls(e),
                    "attachment_path": f"attachments/engagement/{_evidence_arcname(e)}" if e.include_in_report else None,
                }
                for e in standalone_evidence
            ],
        }

        # For JSON_LAYOUT_ZIP, also emit the layout structure so consumers
        # can render in the same section order / TEXT-section content as the
        # PDF and Markdown formats. Resource sections (findings/testcases/
        # cleanup_artifacts) just signal the type — the actual records live
        # in the top-level arrays above (which are already filtered by the
        # frontend's per-resource selection).
        if config.report_format == ReportFormat.JSON_LAYOUT_ZIP:
            # Each section is a block: ``block_type`` and its stored
            # ``options``; ``type`` (the old kind) stays for existing
            # consumers and is null for the kinds that are not one. A text
            # block linked to a library item exports the item's text.
            lib = block_inputs["content_items"]
            export_data["layout"] = {
                "id": layout.id,
                "name": layout.name,
                "is_default": layout.is_default,
                "settings": layout.settings or None,
                "sections": [
                    {
                        "type": s.section_type.value if s.section_type else None,
                        "block_type": s.block_type or "text",
                        "options": s.options or None,
                        "content_ref_id": s.content_ref_id,
                        "title": s.title,
                        "sort_order": s.sort_order,
                        "content": ((lib.get(s.content_ref_id, s.content) if s.content_ref_id else s.content)
                                    if (s.block_type or "text") == "text" else None),
                        "page_break_before": bool(s.page_break_before),
                        "classification": _cls(s),
                    }
                    for s in sections
                ],
            }

        if mark_engine:
            top = mark_engine.highest(exported_levels)
            banner = mark_engine.banner(top) if top else None
            export_data["marking"] = {
                "profile": marking_profile.name,
                "scheme": mark_engine.scheme,
                "banner": banner[0] if banner else None,
                "banner_level": top,
                "distribution_statement": mark_engine.distribution_statement,
            }

        # Build the archive into a spooled tempfile so memory usage stays
        # bounded regardless of evidence aggregate size — the response
        # side streams chunks back via ``StreamingResponse`` rather than
        # materialising the whole archive as one ``bytes`` payload.
        # Failures unwind via the explicit ``except: close()`` below;
        # the normal-completion close runs inside ``_stream_spooled_zip``
        # when the streaming generator exhausts.
        spooled = tempfile.SpooledTemporaryFile(
            max_size=_ZIP_SPOOL_THRESHOLD, mode="w+b"
        )
        try:
            with zipfile.ZipFile(spooled, 'w', zipfile.ZIP_DEFLATED) as zf:
                # Write JSON
                json_content = json.dumps(export_data, indent=2, ensure_ascii=False)
                await asyncio.to_thread(zf.writestr, "engagement_export.json", json_content)

                # Download and bundle evidence files
                if config.include_evidence:
                    # GHSA-q8q6-22jx-7rjj: sum recorded file sizes from the DB row
                    # before any object-store round-trip. include_in_report mirrors what
                    # the loops below will write, so the cap matches what the
                    # archive would otherwise have grown to.
                    #
                    # Defense-in-depth over the recorded size: HEAD each object
                    # first and use ``max(recorded, actual)``. An operator with
                    # direct object-store access could have swapped in a larger file
                    # after upload, defeating the cap if we trusted the DB
                    # value alone. One HEAD per file is cheap (metadata only,
                    # no body transfer); missing objects return None and
                    # fall back to the recorded value.
                    async def _effective_size(e) -> int:
                        recorded = e.file_size or 0
                        meta = await storage_service.head_object(e.filename)
                        actual = (meta or {}).get("size") or 0
                        return max(recorded, actual)

                    finding_evidence_bytes = 0
                    for f in findings:
                        for e in (f.evidence or []):
                            if e.include_in_report and e.filename:
                                finding_evidence_bytes += await _effective_size(e)

                    standalone_evidence_bytes = 0
                    for e in standalone_evidence:
                        if e.include_in_report and e.filename:
                            standalone_evidence_bytes += await _effective_size(e)

                    total_evidence_bytes = finding_evidence_bytes + standalone_evidence_bytes
                    if total_evidence_bytes > REPORT_EXPORT_MAX_EVIDENCE_BYTES:
                        logger.warning(
                            "Refused JSON_ZIP export of engagement %s by user %s: "
                            "%d evidence bytes > %d cap",
                            engagement.id, current_user.id,
                            total_evidence_bytes, REPORT_EXPORT_MAX_EVIDENCE_BYTES,
                        )
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail=(
                                f"Evidence export aggregate "
                                f"({total_evidence_bytes // (1024*1024)} MiB) exceeds "
                                f"the {REPORT_EXPORT_MAX_EVIDENCE_BYTES // (1024*1024)} "
                                "MiB limit. Deselect 'include evidence' or reduce the "
                                "engagement's evidence set."
                            ),
                        )

                    # Finding evidence
                    for f in findings:
                        for e in (f.evidence or []):
                            if e.include_in_report and e.filename:
                                try:
                                    file_bytes = await storage_service.download_file(e.filename)
                                    arc_name = _evidence_arcname(e)
                                    if not arc_name.endswith("_" + (e.original_filename or "")):
                                        logger.warning(
                                            "GHSA-fwvp: sanitized evidence %s original_filename %r → %r for ZIP export",
                                            e.id, e.original_filename, arc_name,
                                        )
                                    # DEFLATE is CPU-bound: off the event loop.
                                    await asyncio.to_thread(zf.writestr, f"attachments/findings/{f.id}/{arc_name}", file_bytes)
                                except Exception:
                                    logger.warning("Evidence %s left out of the export: download failed", e.id, exc_info=True)  # Skip files that can't be downloaded

                    # Standalone engagement evidence
                    for e in standalone_evidence:
                        if e.include_in_report and e.filename:
                            try:
                                file_bytes = await storage_service.download_file(e.filename)
                                arc_name = _evidence_arcname(e)
                                if not arc_name.endswith("_" + (e.original_filename or "")):
                                    logger.warning(
                                        "GHSA-fwvp: sanitized standalone evidence %s original_filename %r → %r for ZIP export",
                                        e.id, e.original_filename, arc_name,
                                    )
                                await asyncio.to_thread(zf.writestr, f"attachments/engagement/{arc_name}", file_bytes)
                            except Exception:
                                logger.warning("Evidence %s left out of the export: download failed", e.id, exc_info=True)
        except Exception:
            # Anything that escapes the build phase (DB read, object-store outage,
            # HTTPException for cap breach) — release the tempfile before
            # the exception unwinds the request.
            spooled.close()
            raise

        spooled.seek(0)
        await _announce_generated()
        filename = _filename("zip", "Export")
        return StreamingResponse(
            _stream_spooled_zip(spooled),
            media_type="application/zip",
            # Only the layout export carries the sections' text.
            headers={"Content-Disposition": content_disposition_attachment(filename),
                     **(_warning_headers() if config.report_format == ReportFormat.JSON_LAYOUT_ZIP else {})},
        )

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported report format"
    )


@router.post("/save-to-engagement", status_code=status.HTTP_201_CREATED, response_model=SavedReport)
async def save_report_to_engagement(
    file: UploadFile = File(...),
    engagement_id: str = Form(...),
    filename: str = Form(...),
    settings: Optional[str] = Form(None, max_length=REPORT_SETTINGS_MAX_CHARS),
    label: Optional[str] = Form(None, max_length=REPORT_LABEL),
    pin: bool = Form(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save a generated report to the engagement.

    Accepts the report blob, uploads it to storage, and creates an Evidence
    record linked to the engagement (standalone — no finding) plus its
    report record (``EngagementReport``, source GENERATED). ``settings`` is
    the generate request as JSON (the ``/reports/generate`` body): it
    records the format, layout, theme and Word template used, for
    "regenerate with the same settings". Without it (an older client) the
    format comes from the file name. ``pin`` makes it the current report.

    The file is saved with ``include_in_report`` false: engagement-level
    evidence marked for the report is bundled into the JSON exports'
    attachments, and a report shouldn't ship inside the next one.
    """
    # 1. Verify engagement exists
    result = await db.execute(
        select(Engagement).where(Engagement.id == engagement_id)
    )
    engagement = result.scalar_one_or_none()
    if not engagement:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Engagement not found",
        )

    # 2. Permission check: generating the report AND adding evidence
    # (it lands as Evidence, so EVIDENCE_CREATE applies as for any upload).
    for perm in (Permission.REPORT_GENERATE, Permission.EVIDENCE_CREATE):
        await require_engagement_perm(current_user, engagement_id, perm, db,
                                      action="save reports for this engagement")

    # 3. Read file content (capped like any evidence upload) and clean the
    # client-supplied name before it's stored or displayed.
    content = await read_upload_capped(
        file, MAX_EVIDENCE_BYTES,
        detail=f"Report exceeds the {MAX_EVIDENCE_BYTES}-byte size limit.",
    )
    filename = sanitize_original_filename(filename, "report")

    return await store_generated_report(db, engagement, content, filename, settings=settings,
                                        label=label, pin=pin, user=current_user)


async def store_generated_report(db: AsyncSession, engagement: Engagement, content: bytes, filename: str, *,
                                 settings: Optional[str], label: Optional[str], pin: bool, user: User) -> dict:
    """Store a generated report's bytes as an engagement attachment
    (Evidence, ``include_in_report`` false) with its ``EngagementReport``
    record (source GENERATED; format, layout / theme / template, settings,
    the finding numbers it printed, SHA-256), pin it when asked, commit and
    log it. ``filename`` is already sanitised; the caller checked
    REPORT_GENERATE and EVIDENCE_CREATE. Shared by /save-to-engagement and
    render jobs (``utils/reports/jobs.py``). Returns the SavedReport fields."""
    from models.evidence import Evidence
    engagement_id = engagement.id
    file_size = len(content)
    report_fields = await _generated_report_fields(db, engagement, settings, filename)

    # Upload to the object store
    # GHSA-h77m-pjqc-5cm3 follow-up: server-derived MIME, not the client's
    # Content-Type header (store_upload). Stored on the object and on the
    # Evidence row that the frontend reads for inline-preview decisions.
    try:
        stored = await store_upload(db, content, filename, fallback_name="report")
    except Exception:
        logger.exception("Report storage upload failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Couldn't store the report file; the server log has the details.",
        )

    # Evidence record (standalone engagement attachment)
    new_evidence = Evidence(
        engagement_id=engagement_id,
        filename=stored.key,
        original_filename=filename,
        file_path=stored.key,
        file_size=file_size,
        mime_type=stored.content_type,
        description=f"Generated report: {filename}",
        include_in_report=False,
        created_by=user.id,
    )
    db.add(new_evidence)
    await db.flush()
    from models.engagement_report import EngagementReport, ReportSource
    from utils.engagement_reports import set_pinned
    report = EngagementReport(
        engagement_id=engagement_id, evidence_id=new_evidence.id, source=ReportSource.GENERATED,
        label=(label or "").strip() or None, created_by=user.id, updated_by=user.id,
        file_sha256=_sha(content), **report_fields,
    )
    db.add(report)
    await db.flush()
    if pin:
        await set_pinned(db, report, True)
    try:
        await db.commit()
    except IntegrityError:  # another report pinned at the same moment
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Another report was pinned at the same time; reload and try again.")
    await db.refresh(new_evidence)

    # Log activity
    from utils.collaboration import create_activity_log

    await create_activity_log(
        db,
        engagement_id=engagement_id,
        user_id=user.id,
        action="saved_report",
        resource_type="engagement_report",
        resource_id=report.id,
        resource_name=report.label or filename,
        details=f"Saved generated {report.format} report: {filename}"
                + (f" (layout {report.layout_name})" if report.layout_name else "")
                + (" and pinned it" if pin else "")
                + f" · SHA-256 {report.file_sha256}",
    )

    return {
        "id": new_evidence.id,
        "report_id": report.id,
        "filename": filename,
        "file_size": file_size,
        "message": "Report saved to engagement evidence",
    }


async def _generated_report_fields(db: AsyncSession, engagement: Engagement, settings: Optional[str],
                                   filename: str) -> dict:
    """The EngagementReport columns for a saved report: format, layout /
    theme / Word template (ids + name snapshots, resolved as generation
    resolves them), the settings, and the finding numbers the report
    printed (worked out again from the settings, as generation does), which
    issuing it makes permanent. 422 on settings that don't parse."""
    engagement_id = engagement.id
    from models.report_docx_template import ReportDocxTemplate
    from utils.engagement_reports import format_from_filename
    if not settings:
        return {"format": format_from_filename(filename)}
    try:
        raw = json.loads(settings)
        if not isinstance(raw, dict):
            raise ValueError("not an object")
        raw["engagement_id"] = engagement_id
        config = ReportConfiguration.model_validate(raw)
    except (ValueError, TypeError) as exc:  # ValidationError is a ValueError
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"settings is not a report configuration: {str(exc)[:300]}")
    from utils.report_issue import report_finding_numbers
    # The PDF password is write-only: the settings record only that the file
    # was protected (the client sends that flag rather than the password).
    # pdf_engine: ignored since the Classic engine was removed (2.9), not recorded.
    stored = config.model_dump(mode="json", exclude={"engagement_id", "pdf_password", "pdf_engine"})
    if config.pdf_password is not None or raw.get("password_protected") is True:
        stored["password_protected"] = True
    out = {
        "format": config.report_format.value,
        "settings": stored,
        "finding_numbers": await report_finding_numbers(db, engagement, config),
    }
    layout = (await db.execute(select(ReportLayout).where(
        ReportLayout.id == config.layout_id, ReportLayout.engagement_id == engagement_id,
    ))).scalar_one_or_none()
    if layout:
        out.update(layout_id=layout.id, layout_name=layout.name)
        # A report that itself compares with an earlier one (a retest) is
        # never the baseline "latest issued" picks for the next retest, or a
        # regenerated retest letter would compare with itself.
        from models.report_layout import ReportSection as _RS
        if (await db.execute(select(_RS.id).where(
                _RS.report_layout_id == layout.id, _RS.block_type == "retest_results").limit(1))).first():
            stored["retest"] = True
    # Theme as generation picks it: the one asked for, else the default, else the system theme.
    theme = None
    if config.theme_id:
        theme = (await db.execute(select(ReportTheme).where(ReportTheme.id == config.theme_id))).scalar_one_or_none()
    if not theme:
        theme = (await db.execute(select(ReportTheme).where(ReportTheme.is_default == True))).scalar_one_or_none()  # noqa: E712
    if not theme:
        theme = (await db.execute(select(ReportTheme).where(ReportTheme.is_system == True)  # noqa: E712
                                  .order_by(ReportTheme.id).limit(1))).scalar_one_or_none()
    if theme:
        out.update(theme_id=theme.id, theme_name=theme.name)
    # What it printed: the request's reference / version, else the theme's.
    from utils.engagement_reports import report_identity
    out["reference"], out["version"] = report_identity(config, theme)
    if config.report_format == ReportFormat.DOCX:
        tpl = None
        if config.docx_template_id:
            tpl = (await db.execute(select(ReportDocxTemplate).where(
                ReportDocxTemplate.id == config.docx_template_id))).scalar_one_or_none()
        else:
            tpl = (await db.execute(select(ReportDocxTemplate).where(
                ReportDocxTemplate.is_default.is_(True)))).scalar_one_or_none()
        if tpl:
            out.update(docx_template_id=tpl.id, docx_template_name=tpl.name)
        else:
            out.update(docx_template_name="Built-in starter")
    return out
