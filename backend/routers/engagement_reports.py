"""An engagement's reports: the generated or uploaded report files, which
one is current, and how each was made.

The file is an Evidence row; ``EngagementReport`` records that it is a
report (models/engagement_report.py). Reading needs the permission that
shows the engagement's evidence (``evidence_view``); pinning, labelling,
uploading, marking and issuing need ``report_generate`` (uploading also
``evidence_create``, as saving a generated report does).
"""
import hashlib
import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.rbac import require_engagement_perm
from database import get_db
from models.engagement import Engagement
from models.engagement_report import EngagementReport, ReportSource
from models.evidence import Evidence
from models.permission import Permission
from models.user import User
from schemas._field_limits import NAME, REPORT_LABEL
from schemas.engagement_report import (
    EngagementReportIssue, EngagementReportIssued, EngagementReportMark, EngagementReportResponse,
    EngagementReportUpdate,
)
from schemas.page import Page
from utils import listing
from utils.partial_update import sent_fields
from utils.collaboration import create_activity_log
from utils.engagement_reports import (
    clean_identity, current_report_id, format_from_filename, is_draft, report_response, set_pinned, to_response,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/engagements", tags=["engagement-reports"])

_RT = "engagement_report"


async def _engagement_or_404(db: AsyncSession, engagement_id: str) -> Engagement:
    eng = (await db.execute(select(Engagement).where(Engagement.id == engagement_id))).scalar_one_or_none()
    if not eng:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")
    return eng


async def _report_or_404(db: AsyncSession, engagement_id: str, report_id: str) -> EngagementReport:
    report = (await db.execute(select(EngagementReport).where(
        EngagementReport.id == report_id, EngagementReport.engagement_id == engagement_id,
    ))).scalar_one_or_none()
    if not report:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    return report


def _clean(v: Optional[str]) -> Optional[str]:
    v = (v or "").strip()
    return v or None


def _report_name(report: EngagementReport, evidence: Optional[Evidence] = None) -> str:
    return report.label or (evidence.original_filename if evidence else None) or report.format


async def _upload_sha256(file: UploadFile) -> Optional[str]:
    """SHA-256 of an upload already read (and stored): read it again from
    the start, in chunks."""
    try:
        await file.seek(0)
        digest = hashlib.sha256()
        while chunk := await file.read(64 * 1024):
            digest.update(chunk)
        return digest.hexdigest()
    except Exception:  # the hash is worked out at issue instead
        logger.warning("Couldn't hash the uploaded report", exc_info=True)
        return None


async def _stored_sha256(evidence: Evidence) -> Optional[str]:
    """SHA-256 of a stored report file, read back from storage; None (and a
    log line) when it can't be read."""
    from utils.storage import storage_service
    try:
        return hashlib.sha256(await storage_service.download_file(evidence.filename)).hexdigest()
    except Exception:
        logger.warning("Couldn't read report file %s to hash it", evidence.id, exc_info=True)
        return None


# Two people pinning at once trip the one-pinned index on the second
# commit: a 409, not a 500.
_PIN_RACE = "Another report was pinned at the same time; reload and try again."


@router.get("/{engagement_id}/reports", response_model=Page[EngagementReportResponse])
async def list_engagement_reports(
    engagement_id: str,
    response: Response,
    page: listing.ListParams = Depends(listing.list_params()),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The engagement's reports, current first (the pinned one, else the
    newest), then newest first; every report unless ``limit`` is given.
    ``sort_by`` (created_at, filename, label, format, file_size) replaces
    that order.
    ``q`` searches the file name, label and layout / theme / template names."""
    await _engagement_or_404(db, engagement_id)
    await require_engagement_perm(current_user, engagement_id, Permission.EVIDENCE_VIEW, db,
                                  action="view this engagement's reports")
    filters = [EngagementReport.engagement_id == engagement_id]
    search_cols = [Evidence.original_filename, EngagementReport.label, EngagementReport.layout_name,
                   EngagementReport.theme_name, EngagementReport.docx_template_name, EngagementReport.produced_in]
    if page.q:
        filters.append(listing.search_clause(page.q, search_cols))
    query = select(EngagementReport, Evidence).join(Evidence, Evidence.id == EngagementReport.evidence_id)
    sortable = {
        "created_at": EngagementReport.created_at,
        "filename": func.lower(Evidence.original_filename),
        "label": func.lower(EngagementReport.label),
        "format": EngagementReport.format,
        "file_size": Evidence.file_size,
    }
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=EngagementReport.id)
    if not page.sort_by:  # the default: the current report first
        order = [EngagementReport.is_pinned.desc(), *order]
    total = (await db.execute(
        select(func.count()).select_from(EngagementReport)
        .join(Evidence, Evidence.id == EngagementReport.evidence_id).where(*filters)
    )).scalar_one()
    listing.set_total(response, total, page)
    q = query.where(*filters).order_by(*order).offset(page.skip)
    if page.limit is not None:
        q = q.limit(page.limit)
    rows = (await db.execute(q)).all()
    current = await current_report_id(db, engagement_id)
    return listing.page([to_response(r, e, current) for r, e in rows], page)


@router.post("/{engagement_id}/reports/upload", status_code=status.HTTP_201_CREATED,
             response_model=EngagementReportResponse)
async def upload_engagement_report(
    engagement_id: str,
    file: UploadFile = File(...),
    label: Optional[str] = Form(None, max_length=REPORT_LABEL),
    produced_in: Optional[str] = Form(None, max_length=NAME),
    pin: bool = Form(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a report produced outside RedWire (another system, a
    transfer). Stored as engagement Evidence, under the same size cap and
    server-derived MIME type as any upload, plus its report record
    (source UPLOADED). Left out of exports' evidence bundles
    (include_in_report false)."""
    await _engagement_or_404(db, engagement_id)
    for perm in (Permission.REPORT_GENERATE, Permission.EVIDENCE_CREATE):
        await require_engagement_perm(current_user, engagement_id, perm, db,
                                      action="upload reports to this engagement")
    from utils.evidence_upload import store_evidence
    produced_in = _clean(produced_in)
    evidence = await store_evidence(
        db, file, engagement_id=engagement_id, uploader=current_user,
        description=(f"Report from {produced_in}" if produced_in else "Uploaded report")[:500],
        include_in_report=False, commit=False,
    )
    report = EngagementReport(
        engagement_id=engagement_id, evidence_id=evidence.id, source=ReportSource.UPLOADED,
        format=format_from_filename(evidence.original_filename),
        label=_clean(label), produced_in=produced_in,
        file_sha256=await _upload_sha256(file),
        created_by=current_user.id, updated_by=current_user.id,
    )
    db.add(report)
    await db.flush()
    if pin:
        await set_pinned(db, report, True)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_PIN_RACE)
    await db.refresh(report)
    await create_activity_log(
        db, engagement_id=engagement_id, user_id=current_user.id, action="uploaded_report",
        resource_type=_RT, resource_id=report.id, resource_name=_report_name(report, evidence),
        details=f"Uploaded report {evidence.original_filename}"
                + (f" (from {produced_in})" if produced_in else "") + (" and pinned it" if pin else ""),
    )
    return await report_response(db, report)


@router.post("/{engagement_id}/reports/mark", status_code=status.HTTP_201_CREATED,
             response_model=EngagementReportResponse)
async def mark_evidence_as_report(
    engagement_id: str,
    payload: EngagementReportMark,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record an existing Evidence file of this engagement as a report
    (source UPLOADED). 409 when it already is one."""
    await _engagement_or_404(db, engagement_id)
    await require_engagement_perm(current_user, engagement_id, Permission.REPORT_GENERATE, db,
                                  action="mark files as reports")
    # Only a file attached to this engagement itself (a finding's or test
    # case's evidence is a screenshot, not a deliverable).
    evidence = (await db.execute(select(Evidence).where(
        Evidence.id == payload.evidence_id, Evidence.engagement_id == engagement_id,
    ))).scalar_one_or_none()
    if not evidence:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evidence not found in this engagement")
    if (await db.execute(select(EngagementReport.id).where(
            EngagementReport.evidence_id == evidence.id))).scalar_one_or_none():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This file is already a report")
    produced_in = _clean(payload.produced_in)
    report = EngagementReport(
        engagement_id=engagement_id, evidence_id=evidence.id, source=ReportSource.UPLOADED,
        format=format_from_filename(evidence.original_filename),
        label=_clean(payload.label), produced_in=produced_in,
        created_by=current_user.id, updated_by=current_user.id,
    )
    db.add(report)
    await db.flush()
    if payload.pin:
        await set_pinned(db, report, True)
    try:
        await db.commit()
    except IntegrityError:  # marked twice at once, or pinned at once
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This file was marked, or another report pinned, at the same time; reload and try again.")
    await db.refresh(report)
    await create_activity_log(
        db, engagement_id=engagement_id, user_id=current_user.id, action="marked_report",
        resource_type=_RT, resource_id=report.id, resource_name=_report_name(report, evidence),
        details=f"Marked {evidence.original_filename} as a report" + (" and pinned it" if payload.pin else ""),
    )
    return await report_response(db, report)


@router.put("/{engagement_id}/reports/{report_id}", response_model=EngagementReportResponse)
async def update_engagement_report(
    engagement_id: str,
    report_id: str,
    payload: EngagementReportUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Set the label (and, for an uploaded report, where it was produced).
    Partial: only the fields sent apply; null or "" clears one."""
    await require_engagement_perm(current_user, engagement_id, Permission.REPORT_GENERATE, db,
                                  action="edit reports")
    report = await _report_or_404(db, engagement_id, report_id)
    sent = sent_fields(payload)
    changes = []
    if "label" in sent and _clean(payload.label) != report.label:
        changes.append(f"label {report.label or '—'} → {_clean(payload.label) or '—'}")
        report.label = _clean(payload.label)
    if "produced_in" in sent and _clean(payload.produced_in) != report.produced_in:
        changes.append(f"produced in {report.produced_in or '—'} → {_clean(payload.produced_in) or '—'}")
        report.produced_in = _clean(payload.produced_in)
    if changes:
        report.updated_by = current_user.id
        await db.commit()
        await db.refresh(report)
        await create_activity_log(
            db, engagement_id=engagement_id, user_id=current_user.id, action="updated_report",
            resource_type=_RT, resource_id=report.id, resource_name=_report_name(report),
            details="; ".join(changes),
        )
    return await report_response(db, report)


async def _pin(engagement_id: str, report_id: str, pinned: bool, db: AsyncSession, current_user: User) -> dict:
    await require_engagement_perm(current_user, engagement_id, Permission.REPORT_GENERATE, db,
                                  action="pin reports")
    report = await _report_or_404(db, engagement_id, report_id)
    if bool(report.is_pinned) != pinned:
        await set_pinned(db, report, pinned)
        report.updated_by = current_user.id
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_PIN_RACE)
        await db.refresh(report)
        await create_activity_log(
            db, engagement_id=engagement_id, user_id=current_user.id,
            action="pinned_report" if pinned else "unpinned_report",
            resource_type=_RT, resource_id=report.id, resource_name=_report_name(report),
            details=("Pinned as the engagement's current report" if pinned
                     else "Unpinned; the newest report is current"),
        )
    return await report_response(db, report)


@router.post("/{engagement_id}/reports/{report_id}/pin", response_model=EngagementReportResponse)
async def pin_engagement_report(
    engagement_id: str,
    report_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Pin this report as the engagement's current one (unpins the other)."""
    return await _pin(engagement_id, report_id, True, db, current_user)


@router.post("/{engagement_id}/reports/{report_id}/unpin", response_model=EngagementReportResponse)
async def unpin_engagement_report(
    engagement_id: str,
    report_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Unpin it: the current report is then the newest."""
    return await _pin(engagement_id, report_id, False, db, current_user)


@router.post("/{engagement_id}/reports/{report_id}/issue", response_model=EngagementReportIssued)
async def issue_engagement_report(
    engagement_id: str,
    report_id: str,
    payload: EngagementReportIssue,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Record that this report went to the client. Permanent: there is no
    un-issue, and issuing twice is a 409.

    A generated report's finding numbers become permanent: each finding it
    printed keeps that number in every later report (a finding already
    numbered keeps its number; one whose printed number another issue gave
    out since gets the next free one). An uploaded report wasn't made here,
    so it is only recorded as issued. ``label`` (sent) renames the report;
    ``reference`` / ``version`` (sent) record what it went out as; ``pin``
    (default true) makes it the current report. A report generated as a
    draft (watermarked) is a 409 unless ``issue_draft``. The file's SHA-256
    goes into the activity log (worked out now for a report saved before
    hashes were recorded)."""
    from utils.report_issue import issue_report
    await require_engagement_perm(current_user, engagement_id, Permission.REPORT_GENERATE, db,
                                  action="issue reports")
    report = await _report_or_404(db, engagement_id, report_id)
    if report.issued_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This report has already been issued")
    if is_draft(report) and not payload.issue_draft:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This file was generated as a draft (watermarked). Generate a final version "
                                   "first, or issue it anyway (issue_draft).")
    evidence = (await db.execute(select(Evidence).where(Evidence.id == report.evidence_id))).scalar_one()
    sent = sent_fields(payload)
    if "label" in sent:
        report.label = _clean(payload.label)
    if "reference" in sent:
        report.reference = clean_identity(payload.reference)
    if "version" in sent:
        report.version = clean_identity(payload.version)
    if not report.file_sha256:  # saved before hashes were recorded, or marked from Evidence
        report.file_sha256 = await _stored_sha256(evidence)
    result = await issue_report(db, report, current_user.id, evidence.original_filename)
    if payload.pin and not report.is_pinned:
        await set_pinned(db, report, True)
    report.updated_by = current_user.id
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Another report was pinned or issued at the same time; reload and try again.")
    await db.refresh(report)
    if report.source == ReportSource.GENERATED:
        what = (f"{result.fixed} finding number{'s' if result.fixed != 1 else ''} made permanent"
                + (f" ({result.moved} given the next free number)" if result.moved else "")
                + (f", {result.kept} already permanent" if result.kept else "")
                + (" (numbers worked out from its saved settings)" if result.recomputed else ""))
    else:
        what = "uploaded report: finding numbers unchanged"
    identity = ", ".join(p for p in ((f"reference {report.reference}" if report.reference else ""),
                                     (f"version {report.version}" if report.version else "")) if p)
    await create_activity_log(
        db, engagement_id=engagement_id, user_id=current_user.id, action="issued_report",
        resource_type=_RT, resource_id=report.id, resource_name=_report_name(report, evidence),
        details=f"Issued {evidence.original_filename}"
                + (f" ({identity})" if identity else "")
                + (" as a draft" if is_draft(report) else "")
                + f"; {what}" + (" and pinned it" if payload.pin else "")
                + (f" · SHA-256 {report.file_sha256}" if report.file_sha256 else ""),
    )
    return {"report": await report_response(db, report), "numbers_fixed": result.fixed,
            "numbers_moved": result.moved, "numbers_kept": result.kept}
