"""Admin → Email → Templates: branding and text of the emails RedWire sends
(utils/email_templates.py has the rules). Admin role only, like SMTP itself:
these emails carry password-reset links. Read-only admins may look and
preview. Changes are in the activity log."""

import asyncio
import base64
import json
import logging

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import ADMIN_ROLES, WRITE_ADMIN_ROLES, get_current_user, require_roles
from database import get_db
from models.auth_settings import AuthSetting, set_auth_setting
from models.user import User
from rate_limit import limiter
from schemas.auth_settings import ConnectionTestResult
from schemas.email_templates import (
    EmailBrandingUpdate,
    EmailDraft,
    EmailPreviewRequest,
    EmailPreviewResponse,
    EmailTemplatesResponse,
    EmailTextUpdate,
)
from utils import email_templates as E
from utils.collaboration import create_activity_log
from utils.partial_update import sent_fields
from utils.site_url import frontend_url
from utils.uploads import read_upload_capped

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/email-templates", tags=["email-templates"])

_READ = [Depends(require_roles(ADMIN_ROLES))]
_WRITE = [Depends(require_roles(WRITE_ADMIN_ROLES))]


def _type(key: str) -> E.EmailType:
    if key not in E.TYPES:
        raise HTTPException(status_code=404, detail="Unknown email type")
    return E.TYPES[key]


async def _catalogue(db: AsyncSession) -> dict:
    rows = await E.stored_rows(db)
    types = []
    for t in E.TYPES.values():
        row = rows.get(E.TEMPLATE_PREFIX + t.key)
        ok, bad = E.valid_overrides(t.key, E.json_object(row.value if row else None))
        types.append({
            "key": t.key, "label": t.label, "description": t.description, "security": t.security,
            "locked": list(t.locked),
            "fields": [{"name": f.name, "label": f.label, "help": f.help, "multiline": f.multiline,
                        "required": f.required, "max_length": f.max_length, "default": f.default,
                        "override": ok.get(f.name)} for f in t.fields],
            "variables": [{"name": v, "description": E.VARIABLES[v][0]} for v in t.variables],
            "ignored_fields": bad,
            "updated_at": row.updated_at if row else None,
            "updated_by": row.updated_by if row else None,  # names: utils.user_refs
        })
    branding = rows.get(E.BRANDING_KEY)
    return {"types": types, "branding": E.branding_values(branding.value if branding else None),
            "branding_defaults": E.BRANDING_DEFAULTS, "has_custom_logo": E.LOGO_KEY in rows}


async def _log(db: AsyncSession, user: User, what: str) -> None:
    await create_activity_log(
        db=db, engagement_id=None, user_id=user.id, action="updated_email_templates",
        resource_type="auth_setting", resource_id="email_templates", resource_name="Email templates", details=what)


@router.get("", response_model=EmailTemplatesResponse, dependencies=_READ)
async def read_email_templates(db: AsyncSession = Depends(get_db)):
    """Every email type with its text fields, defaults and variables, and the branding."""
    return await _catalogue(db)


@router.put("/branding", response_model=EmailTemplatesResponse, dependencies=_WRITE)
async def update_email_branding(
    payload: EmailBrandingUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change the branding values sent; the rest stay. One bad value and nothing is saved."""
    rows = await E.stored_rows(db)
    values = E.branding_values(rows[E.BRANDING_KEY].value if E.BRANDING_KEY in rows else None)
    changed = {k: v for k, v in sent_fields(payload, required=tuple(E.BRANDING_DEFAULTS)).items()
               if values[k] != v}
    for name, value in changed.items():
        if error := E.branding_error(name, value):
            raise HTTPException(status_code=400, detail=f"{name.replace('_', ' ').capitalize()} {error}.")
    if changed.get("logo") == "custom" and E.LOGO_KEY not in rows:
        raise HTTPException(status_code=400, detail="Upload a logo first.")
    if changed:
        await set_auth_setting(db, E.BRANDING_KEY, json.dumps({**values, **changed}), current_user.id)
        await db.commit()
        await _log(db, current_user, "Email branding: " + ", ".join(
            f"{k.replace('_', ' ')} set to {v}" if k in ("content_level", "logo") else f"{k.replace('_', ' ')} changed"
            for k, v in changed.items()))
    return await _catalogue(db)


@router.post("/logo", response_model=EmailTemplatesResponse, dependencies=_WRITE)
async def upload_email_logo(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Use an uploaded PNG or JPEG (at most 512 KB) as the logo in emails. It is
    scaled down and re-encoded before it is stored."""
    data = await read_upload_capped(file, E.LOGO_UPLOAD_MAX, detail="The logo is too large: at most 512 KB.")
    try:
        logo = await asyncio.to_thread(E.clean_logo, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    rows = await E.stored_rows(db)
    values = E.branding_values(rows[E.BRANDING_KEY].value if E.BRANDING_KEY in rows else None)
    await set_auth_setting(db, E.LOGO_KEY, logo, current_user.id)
    await set_auth_setting(db, E.BRANDING_KEY, json.dumps({**values, "logo": "custom"}), current_user.id)
    await db.commit()
    await _log(db, current_user, "Email logo uploaded")
    return await _catalogue(db)


@router.delete("/logo", status_code=204, dependencies=_WRITE)
async def delete_email_logo(db: AsyncSession = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Delete the uploaded logo and go back to RedWire's. 404 when none is uploaded."""
    rows = await E.stored_rows(db)
    if E.LOGO_KEY not in rows:
        raise HTTPException(status_code=404, detail="No logo is uploaded")
    values = E.branding_values(rows[E.BRANDING_KEY].value if E.BRANDING_KEY in rows else None)
    if values["logo"] == "custom":
        values["logo"] = "default"
    await set_auth_setting(db, E.BRANDING_KEY, json.dumps(values), current_user.id)
    await db.execute(delete(AuthSetting).where(AuthSetting.key == E.LOGO_KEY))
    await db.commit()
    await _log(db, current_user, "Email logo deleted")


def _merge_text(t: E.EmailType, saved: dict[str, str], sent: dict) -> tuple[dict[str, str], dict[str, str]]:
    """(overrides with the sent fields applied, errors by field). A field sent
    as null, or as the default text, has no override."""
    out, errors = dict(saved), {}
    defaults = {f.name: f.default for f in t.fields}
    for name, text in sent.items():
        if isinstance(text, str):
            text = text.replace("\r\n", "\n")
        if name in defaults and (text is None or text == defaults[name]):
            out.pop(name, None)
        elif error := E.field_error(t, name, text):
            errors[name] = error
        else:
            out[name] = text
    return out, errors


@router.put("/types/{template_key}", response_model=EmailTemplatesResponse, dependencies=_WRITE)
async def update_email_text(
    template_key: str,
    payload: EmailTextUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Change some of an email's text fields; null goes back to the default.
    One bad field and nothing is saved."""
    key, t = template_key, _type(template_key)
    row = (await E.stored_rows(db)).get(E.TEMPLATE_PREFIX + key)
    saved, _ = E.valid_overrides(key, E.json_object(row.value if row else None))
    merged, errors = _merge_text(t, saved, payload.fields)
    if errors:
        labels = {f.name: f.label for f in t.fields}
        raise HTTPException(status_code=400, detail=" ".join(
            f"“{labels.get(n, n)}” {e}." for n, e in errors.items()))
    if merged != saved or (row and not merged):
        if merged:
            await set_auth_setting(db, E.TEMPLATE_PREFIX + key, json.dumps(merged), current_user.id)
        else:
            await db.execute(delete(AuthSetting).where(AuthSetting.key == E.TEMPLATE_PREFIX + key))
        await db.commit()
        await _log(db, current_user, f"{t.label} email: " + (
            ", ".join(sorted(n for n in {*merged, *saved} if merged.get(n) != saved.get(n))) + " changed"
            if merged else "back to the default text"))
    return await _catalogue(db)


@router.delete("/types/{template_key}", status_code=204, dependencies=_WRITE)
async def reset_email_text(template_key: str, db: AsyncSession = Depends(get_db),
                           current_user: User = Depends(get_current_user)):
    """Go back to an email's default text. 404 when it already has it."""
    t = _type(template_key)
    if E.TEMPLATE_PREFIX + template_key not in await E.stored_rows(db):
        raise HTTPException(status_code=404, detail="This email already uses the default text")
    await db.execute(delete(AuthSetting).where(AuthSetting.key == E.TEMPLATE_PREFIX + template_key))
    await db.commit()
    await _log(db, current_user, f"{t.label} email: back to the default text")


async def _draft(db: AsyncSession, key: str, draft: EmailDraft) -> tuple[E.RenderedEmail, dict[str, str]]:
    """The email with example values, as saved plus the draft's valid values."""
    t = _type(key)
    rows = await E.stored_rows(db)
    config = await E.load_config(db)
    values = E.branding_values(rows[E.BRANDING_KEY].value if E.BRANDING_KEY in rows else None)
    errors = {}
    for name, value in draft.branding.model_dump(exclude_none=True).items():
        if error := E.branding_error(name, value):
            errors[f"branding.{name}"] = error
        else:
            values[name] = value
    merged, text_errors = _merge_text(t, config.overrides.get(key, {}), draft.fields)
    logo = rows[E.LOGO_KEY].value if E.LOGO_KEY in rows else None
    config = E.EmailConfig(E.make_brand(values, logo), {**config.overrides, key: merged})
    return E.sample(config, key, frontend_url()), {**errors, **text_errors}


@router.post("/preview", response_model=EmailPreviewResponse, dependencies=_READ)
async def preview_email(payload: EmailPreviewRequest, db: AsyncSession = Depends(get_db)):
    """The email as it would be sent, with example values and the editor's
    unsaved changes. Nothing is saved or sent; the links lead nowhere useful."""
    email, errors = await _draft(db, payload.key, payload)
    html = email.html
    if email.logo:  # no cid: outside a mail client
        html = html.replace(f"cid:{E.LOGO_CID}", "data:image/png;base64," + base64.b64encode(email.logo).decode())
    return {"subject": email.subject, "html": html, "text": email.text, "errors": errors}


@router.post("/types/{template_key}/test", response_model=ConnectionTestResult, dependencies=_WRITE)
@limiter.limit("10/minute")
async def send_email_sample(
    request: Request,
    response: Response,
    template_key: str,
    payload: EmailDraft,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Send the previewed email, with example values, to your own address."""
    from utils.email_service import send_email
    email, errors = await _draft(db, template_key, payload)
    if errors:
        raise HTTPException(status_code=400, detail="Fix the marked fields first.")
    try:
        sent = await send_email(db, current_user.email, f"[Test] {email.subject}", email.html, email.text,
                                logo=email.logo)
    except Exception as exc:
        logger.warning("email sample failed", exc_info=True)
        raise HTTPException(status_code=400, detail="The mail server refused it. Check SMTP with Send Test Email.") from exc
    if not sent:
        return {"success": False, "message": "Email is off or not set up yet (SMTP tab)."}
    return {"success": True, "message": f"Sent to {current_user.email}"}
