"""Render jobs: queue a report (or several) and fetch the files when built.

The work and where its state lives: ``utils/reports/jobs.py``. A job is
visible to the user who created it, nobody else (an administrator included:
the files can hold a password-protected PDF's content and the creator's
selection); anyone else gets 404. Creating one needs report_generate on the
engagement (and evidence_create to save the files to it), checked again
when it runs and when a file is downloaded.
"""
from __future__ import annotations

import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.rbac import require_engagement_perm
from database import get_db
from models.engagement import Engagement
from models.permission import Permission
from models.report_layout import ReportLayout
from models.user import User
from schemas.report import SavedReport
from schemas.report_jobs import ReportJobFileSave, ReportJobRequest, ReportJobResponse
from utils.reports import jobs
from utils.uploads import MAX_EVIDENCE_BYTES, content_disposition_attachment

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reports/jobs", tags=["reports"])

_UNAVAILABLE = "Report jobs are unavailable right now (Redis is unreachable). Use Generate without a job."


async def _redis():
    r = await jobs.redis()
    if r is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_UNAVAILABLE,
                            headers={"Retry-After": "30"})
    return r


async def _view(r, job: dict) -> dict:
    out = {k: v for k, v in job.items() if k not in ("user_id",)}
    out["queue_position"] = (await jobs.queue_position(r, job["id"])) if job["state"] in jobs.ACTIVE_STATES else None
    out["files"] = [{**{k: v for k, v in f.items() if k not in ("storage_key", "record")},
                     "download_url": f"/reports/jobs/{job['id']}/files/{f['n']}"}
                    for f in job.get("files") or []]
    return out


async def _own_job(r, job_id: str, user: User) -> dict:
    job = await jobs.current(r, job_id)
    if job is None or job.get("user_id") != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report job not found")
    return job


@router.post("", response_model=ReportJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_report_job(
    body: ReportJobRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Queue a report to be built in the background: the /reports/generate
    body, or with ``bundle`` several files from one request (full report,
    executive brief, findings spreadsheet, attestation letter...). Answers
    202 with the job; poll GET /reports/jobs/{id}. Needs report_generate on
    the engagement (and evidence_create with ``save_to_engagement``). At
    most three unfinished jobs per user (429) and twenty in the queue (503)."""
    engagement = await db.get(Engagement, body.engagement_id)
    if not engagement:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")
    await require_engagement_perm(current_user, body.engagement_id, Permission.REPORT_GENERATE, db,
                                  action="generate reports")
    if body.save_to_engagement:
        await require_engagement_perm(current_user, body.engagement_id, Permission.EVIDENCE_CREATE, db,
                                      action="save reports for this engagement")

    base = body.model_dump(exclude={"bundle", "zip", "save_to_engagement", "pin", "pdf_password"})
    raw_items = body.bundle or [None]
    layout_ids = {(i.layout_id if i and i.layout_id else body.layout_id) for i in raw_items}
    layouts = {row.id: row.name for row in (await db.execute(
        select(ReportLayout.id, ReportLayout.name)
        .where(ReportLayout.id.in_(layout_ids), ReportLayout.engagement_id == body.engagement_id))).all()}
    missing = layout_ids - set(layouts)
    if missing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Report layout not found for this engagement")

    from schemas.report import ReportConfiguration, ReportFormat
    items: List[jobs.PlanItem] = []
    for it in raw_items:
        overrides = {k: v for k, v in (it.model_dump(exclude={"label"}, exclude_none=True) if it else {}).items()}
        fmt = overrides.get("report_format", body.report_format)
        cfg = ReportConfiguration.model_validate({**base, **overrides})
        if fmt == ReportFormat.PDF and body.pdf_password is not None:
            cfg.pdf_password = body.pdf_password      # stays in this process
        name = layouts[cfg.layout_id]
        items.append(jobs.PlanItem(config=cfg, label=(it.label if it and it.label else name) or "Report",
                                   layout_name=name or "Report"))

    r = await _redis()
    if await jobs.count_active(r, current_user.id) >= jobs.MAX_ACTIVE_PER_USER:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                            detail=f"You already have {jobs.MAX_ACTIVE_PER_USER} report jobs queued or running. "
                                   "Wait for one to finish or cancel one.")
    if await r.zcard(jobs.QUEUE_KEY) >= jobs.MAX_QUEUE:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="The report queue is full. Try again in a few minutes.",
                            headers={"Retry-After": "60"})
    plan = jobs.Plan(engagement_id=engagement.id, items=items, zip=body.zip,
                     save=body.save_to_engagement, pin=body.pin and body.save_to_engagement)
    try:
        job = await jobs.create(r, current_user, engagement, plan)
    except jobs.JobsUnavailable:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_UNAVAILABLE)
    return await _view(r, job)


@router.get("", response_model=List[ReportJobResponse])
async def list_report_jobs(current_user: User = Depends(get_current_user)):
    """Your report jobs, newest first: unfinished ones, and finished ones
    until their files expire (an hour by default)."""
    r = await _redis()
    return [await _view(r, j) for j in await jobs.jobs_of(r, current_user.id)]


@router.get("/{job_id}", response_model=ReportJobResponse)
async def get_report_job(job_id: str, current_user: User = Depends(get_current_user)):
    """A report job you created: state (queued, running, done, failed,
    cancelled), queue position, progress, error, and when done its files
    with download links. 404 for anyone else's."""
    r = await _redis()
    return await _view(r, await _own_job(r, job_id, current_user))


@router.get("/{job_id}/files/{file_id}", response_class=StreamingResponse,
            responses={200: {"content": {"application/octet-stream": {}},
                             "description": "The file, as an attachment"}})
async def download_report_job_file(
    job_id: str,
    file_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """One file of a finished job you created (``file_id``: its number in
    the job), streamed from storage.
    report_generate on the engagement is checked again."""
    from utils.storage import storage_service
    r = await _redis()
    job = await _own_job(r, job_id, current_user)
    entry = next((f for f in job.get("files") or [] if f.get("n") == file_id), None)
    if entry is None or job["state"] != jobs.DONE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    await require_engagement_perm(current_user, job["engagement_id"], Permission.REPORT_GENERATE, db,
                                  action="generate reports")
    try:
        chunks = await storage_service.get_file_stream(entry["storage_key"])
    except Exception:
        logger.warning("report job %s file %s: missing from storage", job_id, file_id, exc_info=True)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The file has expired")
    headers = {"Content-Disposition": content_disposition_attachment(entry["filename"])}
    if entry.get("sha256"):
        headers["X-Report-SHA256"] = entry["sha256"]
    if entry.get("size"):
        headers["Content-Length"] = str(entry["size"])
    return StreamingResponse(chunks, media_type=entry.get("media_type") or "application/octet-stream",
                             headers=headers)


@router.post("/{job_id}/files/{file_id}/save", status_code=status.HTTP_201_CREATED, response_model=SavedReport)
async def save_report_job_file(
    job_id: str,
    file_id: int,
    body: ReportJobFileSave,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Save one file of a finished job you created to its engagement: an
    Evidence file plus its report record (format, layout, theme, settings,
    finding numbers, SHA-256, all as recorded when it was built). ``pin``
    makes it the current report. The bytes come from the server's own copy,
    checked against the hash taken when it was built. Needs report_generate
    and evidence_create. 409 when it is already saved."""
    from models.engagement_report import EngagementReport
    from routers.reports import store_generated_report
    from utils.reports.report_signing import sha256_hex
    from utils.storage import storage_service
    expired = HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="The file has expired. Generate the report again to save it.")
    r = await _redis()
    job = await _own_job(r, job_id, current_user)
    for perm in (Permission.REPORT_GENERATE, Permission.EVIDENCE_CREATE):
        await require_engagement_perm(current_user, job["engagement_id"], perm, db,
                                      action="save reports for this engagement")
    if not await jobs.claim_save(r, job_id, file_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This report is already being saved")
    try:
        job = await jobs.load(r, job_id) or {}      # again: another save may just have finished
        entry = next((f for f in job.get("files") or [] if f.get("n") == file_id), None)
        if entry is None or job.get("state") != jobs.DONE:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
        if entry["kind"] != "report":
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="Save the report files one by one, not the zip")
        if entry.get("saved_report_id") and (await db.execute(select(EngagementReport.id).where(
                EngagementReport.id == entry["saved_report_id"]))).scalar_one_or_none():
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="This report is already saved to the engagement")
        if not entry.get("record"):                 # built before an upgrade
            raise expired
        if entry["size"] > MAX_EVIDENCE_BYTES:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                detail=f"Report exceeds the {MAX_EVIDENCE_BYTES}-byte size limit.")
        engagement = await db.get(Engagement, job["engagement_id"])
        if engagement is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Engagement not found")
        try:
            content = await storage_service.download_file(entry["storage_key"])
        except Exception:
            logger.warning("report job %s file %s: missing from storage", job_id, file_id, exc_info=True)
            raise expired
        if sha256_hex(content) != entry["sha256"]:
            logger.error("report job %s file %s: stored bytes don't match the hash taken when built", job_id, file_id)
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail="The stored file doesn't match the report that was built. Generate it again.")
        saved = await store_generated_report(db, engagement, content, entry["filename"], fields=entry["record"],
                                             label=body.label, pin=body.pin, user=current_user)
        await jobs.mark_saved(r, job_id, file_id, saved["report_id"], saved["id"])
        return saved
    finally:
        await jobs.release_save(r, job_id, file_id)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_report_job(job_id: str, current_user: User = Depends(get_current_user)):
    """Cancel a queued job, ask a running one to stop before its next file
    (the file being built finishes first, then is thrown away), or delete a
    finished job and its files. Files already saved to the engagement stay."""
    r = await _redis()
    job = await _own_job(r, job_id, current_user)
    if job["state"] in jobs.ACTIVE_STATES:
        await jobs.request_cancel(r, job)
    else:
        await jobs.forget(r, job)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
