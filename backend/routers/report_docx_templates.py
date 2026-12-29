"""Customer Word (.docx) report templates (docxtpl / Jinja).

A global library with an optional client link, under the same permissions
as report themes and report layout templates: any signed-in user lists,
reads and downloads it (the report builder offers it); managing (upload,
replace, edit, delete, validate) needs ``manage_report_layout_templates``.
Listing for an engagement (``?engagement_id=``) needs report_generate there
and puts the engagement's client's templates first, newest first.

A client link follows the clients rule (routers/clients.py): a reader who
can't see the client gets no client id or name (``client_hidden`` is set),
a ``client_id`` filter on such a client lists nothing, and a manager can
neither link a template to such a client nor clear its link by omission.

Every upload is checked (``utils/reports/word/validate.py``): a real .docx,
no macros, bounded size and expansion, then a sample render in the sandboxed
render process. A template that doesn't parse is refused; a runtime problem
is stored as a warning.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.permissions import require_global_permission
from auth.rbac import require_engagement_perm
from database import get_db
from models.client import Client
from models.engagement import Engagement
from models.permission import Permission
from models.report_docx_template import ReportDocxTemplate
from models.user import User
from schemas._field_limits import DESCRIPTION, NAME, UUID_FIELD
from schemas.report_docx_template import (
    DocxTemplateVariables,
    ReportDocxTemplateResponse,
    ReportDocxTemplateUpdate,
)
from utils import storage_tx
from utils.collaboration import create_activity_log
from utils.storage import storage_service
from utils.timeutil import utcnow
from utils.uploads import (
    DOCX_MIME,
    MAX_DOCX_TEMPLATE_BYTES,
    content_disposition_attachment,
    read_upload_capped,
    sanitize_original_filename,
    storage_key,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/report-docx-templates", tags=["report-docx-templates"])

_RESOURCE = "report_docx_template"
_NOTES = [
    "Plain values go inside a sentence: {{ f.title }}. Values are escaped, so data can't change the document.",
    "Rich (markdown) fields go on a paragraph of their own: {{p f.description }}. Test with {% if f.description %}; "
    "f.description.text is the raw markdown.",
    "Loops: {%p for f in findings %} … {%p endfor %} around paragraphs, {%tr for f in findings %} … "
    "{%tr endfor %} in table rows. {% cellbg f.severity_color %} at the start of a cell shades it.",
    "Images: {{ e.image }} inside a paragraph (page width), or {{ image(e, 3) }} for 3 inches.",
    "Templates run in a sandbox: no attribute tricks, no |safe, ranges up to 10,000, and a time and memory limit.",
]


# ── permissions ──────────────────────────────────────────────────────────────

async def _require_manage(user: User, db: AsyncSession) -> None:
    await require_global_permission(Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, user, db,
                                    "manage Word report templates")


async def _visible_clients(user: User, db: AsyncSession) -> Optional[set]:
    """Client ids the user can see (grants and their descendants); None =
    every client. The clients list's rule."""
    from routers.clients import get_accessible_client_ids, sees_every_client
    if await sees_every_client(user, db):
        return None
    return await get_accessible_client_ids(user.id, db)


def _client_shown(client_id: Optional[str], visible: Optional[set]) -> bool:
    return not client_id or visible is None or client_id in visible


async def _sees_hidden_rows(user: User, db: AsyncSession) -> bool:
    """Template managers see a hidden client's templates (as "a client you
    can't see") so they can manage the library; everyone else doesn't see
    them at all: a customer's template carries its name and letterhead."""
    from auth.permissions import has_global_permission
    return await has_global_permission(user, Permission.MANAGE_REPORT_LAYOUT_TEMPLATES, db)


async def _get_visible(db: AsyncSession, user: User, template_id: str) -> ReportDocxTemplate:
    """_get, refused like a missing one when the template belongs to a
    client the caller can't see (and they don't manage templates)."""
    row = await _get(db, template_id)
    if row.client_id and not _client_shown(row.client_id, await _visible_clients(user, db)) \
            and not await _sees_hidden_rows(user, db):
        raise HTTPException(status_code=404, detail="Word template not found")
    return row


# ── helpers ──────────────────────────────────────────────────────────────────

def _status(row: ReportDocxTemplate) -> str:
    if row.last_validated_at is None:
        return "unvalidated"
    return "warning" if row.validation_error else "ok"


def _out(row: ReportDocxTemplate, client_name: Optional[str] = None, linked: bool = False,
         visible: Optional[set] = None) -> dict:
    shown = _client_shown(row.client_id, visible)
    return {
        "id": row.id, "name": row.name, "description": row.description,
        "client_id": row.client_id if shown else None, "client_name": client_name if shown else None,
        "client_hidden": not shown, "original_filename": row.original_filename, "file_size": row.file_size,
        "sha256": row.sha256, "is_default": bool(row.is_default), "last_validated_at": row.last_validated_at,
        "validation_error": row.validation_error, "validation_status": _status(row), "client_linked": linked,
        "created_at": row.created_at, "updated_at": row.updated_at,
        "created_by": row.created_by, "updated_by": row.updated_by,
    }


async def _client_name(db: AsyncSession, client_id: Optional[str]) -> Optional[str]:
    if not client_id:
        return None
    return (await db.execute(select(Client.name).where(Client.id == client_id))).scalar_one_or_none()


async def _get(db: AsyncSession, template_id: str) -> ReportDocxTemplate:
    row = (await db.execute(select(ReportDocxTemplate).where(ReportDocxTemplate.id == template_id))).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Word template not found")
    return row


async def _check_client(db: AsyncSession, client_id: Optional[str], visible: Optional[set]) -> Optional[str]:
    """The client to link (None = global). A client the caller can't see
    is refused like a missing one, so the check doesn't reveal it."""
    client_id = (client_id or "").strip() or None
    if client_id and (not _client_shown(client_id, visible) or await _client_name(db, client_id) is None):
        raise HTTPException(status_code=400, detail="Client not found")
    return client_id


async def _row_out(db: AsyncSession, user: User, row: ReportDocxTemplate) -> dict:
    visible = await _visible_clients(user, db)
    return _out(row, await _client_name(db, row.client_id), visible=visible)


async def _checked_upload(file: UploadFile) -> tuple[bytes, str, list[str], Optional[str]]:
    """Read and check an uploaded template. Returns (bytes, display name,
    package warnings, runtime warning). 400 when it isn't acceptable."""
    from utils.reports.word.validate import TemplateRejected, check_package
    content = await read_upload_capped(
        file, MAX_DOCX_TEMPLATE_BYTES,
        detail=f"The template is larger than the {MAX_DOCX_TEMPLATE_BYTES // (1024 * 1024)} MB limit.")
    try:
        warnings = await asyncio.to_thread(check_package, content, file.filename, MAX_DOCX_TEMPLATE_BYTES)
        runtime = await _sample_render(content)
    except TemplateRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return content, sanitize_original_filename(file.filename, "template.docx"), warnings, runtime


async def _sample_render(content: bytes) -> Optional[str]:
    """The runtime problem rendering ``content`` against the sample context,
    or None. Raises TemplateRejected for a template that can't work."""
    from routers.reports import _RENDER_SLOTS
    from utils.reports.word.render import DocxRenderError
    from utils.reports.word.validate import validate_template
    async with _RENDER_SLOTS:
        try:
            result = await asyncio.to_thread(validate_template, content)
        except DocxRenderError as exc:  # internal: never blocks the upload
            return exc.message
    return result.error


def _stored_error(runtime: Optional[str], warnings: list[str]) -> Optional[str]:
    parts = ([runtime] if runtime else []) + list(warnings)
    return "\n".join(parts)[:4000] if parts else None


async def _log(db, user: User, action: str, row: ReportDocxTemplate, details: str) -> None:
    await create_activity_log(db, engagement_id=None, user_id=user.id, action=action, resource_type=_RESOURCE,
                              resource_id=row.id, resource_name=row.name, details=details)


# ── reference & starter (before /{template_id}) ──────────────────────────────

@router.get("/variables", response_model=DocxTemplateVariables)
async def list_template_variables(db: AsyncSession = Depends(get_db),
                                  current_user: User = Depends(get_current_user)):
    """Every variable a Word template can use, with type, description,
    example and a copyable snippet."""
    from utils.reports.word.variables import reference
    return {"variables": reference(), "notes": _NOTES}


@router.get("/starter", response_class=Response, responses={200: {"content": {DOCX_MIME: {}},
            "description": "The built-in starter template"}})
async def download_starter_template(db: AsyncSession = Depends(get_db),
                                    current_user: User = Depends(get_current_user)):
    """The built-in starter template: a base to customise."""
    from utils.reports.word.generator import starter_template_bytes
    data = await asyncio.to_thread(starter_template_bytes)
    return Response(content=data, media_type=DOCX_MIME,
                    headers={"Content-Disposition": content_disposition_attachment("redwire-starter-template.docx")})


# ── CRUD ─────────────────────────────────────────────────────────────────────

@router.get("", response_model=List[ReportDocxTemplateResponse])
async def list_docx_templates(
    client_id: Optional[str] = Query(None, max_length=UUID_FIELD),
    engagement_id: Optional[str] = Query(None, max_length=UUID_FIELD),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The library, by name. ``client_id`` keeps one client's templates.
    ``engagement_id`` orders for that engagement's report: its client's
    templates first (newest first, flagged ``client_linked``), then the rest."""
    eng_client = None
    if engagement_id:
        eng = (await db.execute(select(Engagement.id, Engagement.client_id)
                                .where(Engagement.id == engagement_id))).one_or_none()
        if eng is None:
            raise HTTPException(status_code=404, detail="Engagement not found")
        await require_engagement_perm(current_user, engagement_id, Permission.REPORT_GENERATE, db,
                                      action="list Word templates for this engagement's report")
        eng_client = eng.client_id

    visible = await _visible_clients(current_user, db)
    if visible is not None and eng_client:
        visible = visible | {eng_client}  # the engagement names its own client
    if client_id and not _client_shown(client_id, visible):
        return []  # a hidden client's templates: as for a client with none
    q = select(ReportDocxTemplate, Client.name).outerjoin(Client, Client.id == ReportDocxTemplate.client_id)
    if client_id:
        q = q.where(ReportDocxTemplate.client_id == client_id)
    rows = (await db.execute(q.order_by(ReportDocxTemplate.name, ReportDocxTemplate.id))).all()
    linked = [r for r in rows if eng_client and r[0].client_id == eng_client]
    linked.sort(key=lambda r: (r[0].updated_at or r[0].created_at), reverse=True)
    rest = [r for r in rows if not (eng_client and r[0].client_id == eng_client)]
    if not await _sees_hidden_rows(current_user, db):
        rest = [r for r in rest if _client_shown(r[0].client_id, visible)]
    return ([_out(t, name, True, visible) for t, name in linked]
            + [_out(t, name, visible=visible) for t, name in rest])


@router.get("/{template_id}", response_model=ReportDocxTemplateResponse)
async def get_docx_template(template_id: str, db: AsyncSession = Depends(get_db),
                            current_user: User = Depends(get_current_user)):
    """One template's metadata and last validation result."""
    return await _row_out(db, current_user, await _get_visible(db, current_user, template_id))


@router.post("", response_model=ReportDocxTemplateResponse, status_code=status.HTTP_201_CREATED)
async def upload_docx_template(
    file: UploadFile = File(...),
    name: str = Form(..., min_length=1, max_length=NAME),
    description: Optional[str] = Form(None, max_length=DESCRIPTION),
    client_id: Optional[str] = Form(None, max_length=UUID_FIELD),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a .docx template. Refused (400) when it isn't a clean .docx or
    its Jinja doesn't parse; a runtime problem on the sample data is kept as
    ``validation_error`` and the template is stored."""
    await _require_manage(current_user, db)
    if not name.strip():
        raise HTTPException(status_code=400, detail="Give the template a name")
    client_id = await _check_client(db, client_id, await _visible_clients(current_user, db))
    content, filename, warnings, runtime = await _checked_upload(file)
    key = storage_key("template.docx", prefix="report-docx-templates")
    await storage_tx.upload(db, content, key, DOCX_MIME)
    row = ReportDocxTemplate(
        name=name.strip(), description=(description or None), client_id=client_id, storage_key=key,
        original_filename=filename, file_size=len(content), sha256=hashlib.sha256(content).hexdigest(),
        is_default=False, last_validated_at=utcnow(), validation_error=_stored_error(runtime, warnings),
        created_by=current_user.id, updated_by=current_user.id,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    await _log(db, current_user, "uploaded_docx_template", row, f"Uploaded Word template {filename} ({len(content)} bytes)"
               + (" with warnings" if row.validation_error else ""))
    return await _row_out(db, current_user, row)


@router.put("/{template_id}/file", response_model=ReportDocxTemplateResponse)
async def replace_docx_template_file(
    template_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Replace the template's file (same checks as an upload)."""
    await _require_manage(current_user, db)
    row = await _get(db, template_id)
    content, filename, warnings, runtime = await _checked_upload(file)
    key = storage_key("template.docx", prefix="report-docx-templates")
    await storage_tx.upload(db, content, key, DOCX_MIME)
    storage_tx.delete_after_commit(db, row.storage_key)
    row.storage_key = key
    row.original_filename = filename
    row.file_size = len(content)
    row.sha256 = hashlib.sha256(content).hexdigest()
    row.last_validated_at = utcnow()
    row.validation_error = _stored_error(runtime, warnings)
    row.updated_by = current_user.id
    await db.commit()
    await db.refresh(row)
    await _log(db, current_user, "replaced_docx_template", row, f"Replaced the file of Word template {row.name} with {filename}")
    return await _row_out(db, current_user, row)


@router.put("/{template_id}", response_model=ReportDocxTemplateResponse)
async def update_docx_template(
    template_id: str,
    data: ReportDocxTemplateUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Edit name, description, client link, or make it the default."""
    await _require_manage(current_user, db)
    row = await _get(db, template_id)
    from utils.partial_update import sent_fields
    sent = sent_fields(data, required=("name", "is_default"))
    changed = []
    if "name" in sent:
        if not data.name.strip():
            raise HTTPException(status_code=400, detail="Give the template a name")
        row.name = data.name.strip()
        changed.append("name")
    if "description" in sent:
        row.description = data.description or None
        changed.append("description")
    if "client_id" in sent:
        visible = await _visible_clients(current_user, db)
        if _client_shown(row.client_id, visible) or data.client_id:
            # A link to a client the caller can't see stays unless they
            # pick another client (the form sends the null it was shown).
            new_client = await _check_client(db, data.client_id, visible)
            if new_client != row.client_id:
                row.client_id = new_client
                changed.append("client")
    if "is_default" in sent and bool(row.is_default) != data.is_default:
        if data.is_default:
            # One default: clear the old one first (partial unique index).
            await db.execute(update(ReportDocxTemplate).where(ReportDocxTemplate.is_default.is_(True),
                                                              ReportDocxTemplate.id != row.id)
                             .values(is_default=False))
            await db.flush()
        row.is_default = data.is_default
        changed.append("default" if data.is_default else "no longer default")
    row.updated_by = current_user.id
    await db.commit()
    await db.refresh(row)
    if changed:
        await _log(db, current_user, "updated_docx_template", row, f"Updated Word template {row.name}: {', '.join(changed)}")
    return await _row_out(db, current_user, row)


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_docx_template(template_id: str, db: AsyncSession = Depends(get_db),
                               current_user: User = Depends(get_current_user)):
    """Delete a template and its file. Reports already generated keep their content."""
    await _require_manage(current_user, db)
    row = await _get(db, template_id)
    name, rid = row.name, row.id
    storage_tx.delete_after_commit(db, row.storage_key)
    await db.delete(row)
    await db.commit()
    await create_activity_log(db, engagement_id=None, user_id=current_user.id, action="deleted_docx_template",
                              resource_type=_RESOURCE, resource_id=rid, resource_name=name,
                              details=f"Deleted Word template {name}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{template_id}/download", response_class=Response, responses={200: {"content": {DOCX_MIME: {}},
            "description": "The template file"}})
async def download_docx_template(template_id: str, db: AsyncSession = Depends(get_db),
                                 current_user: User = Depends(get_current_user)):
    """The template file, as uploaded."""
    row = await _get_visible(db, current_user, template_id)
    try:
        data = await storage_service.download_file(row.storage_key)
    except Exception:
        logger.exception("Word template %s: file missing from the object store", row.id)
        raise HTTPException(status_code=404, detail="The template file is missing from storage")
    return Response(content=data, media_type=DOCX_MIME,
                    headers={"Content-Disposition": content_disposition_attachment(row.original_filename)})


@router.post("/{template_id}/validate", response_model=ReportDocxTemplateResponse)
async def validate_docx_template(template_id: str, db: AsyncSession = Depends(get_db),
                                 current_user: User = Depends(get_current_user)):
    """Re-run the checks and the sample render (after a variable was added,
    say) and store the result."""
    await _require_manage(current_user, db)
    row = await _get(db, template_id)
    from utils.reports.word.validate import TemplateRejected, check_package
    try:
        content = await storage_service.download_file(row.storage_key)
    except Exception:
        logger.exception("Word template %s: file missing from the object store", row.id)
        raise HTTPException(status_code=404, detail="The template file is missing from storage")
    try:
        warnings = await asyncio.to_thread(check_package, content, row.original_filename, MAX_DOCX_TEMPLATE_BYTES)
        runtime = await _sample_render(content)
        error = _stored_error(runtime, warnings)
    except TemplateRejected as exc:
        error = str(exc)
    row.last_validated_at = utcnow()
    row.validation_error = error
    await db.commit()
    await db.refresh(row)
    return await _row_out(db, current_user, row)
