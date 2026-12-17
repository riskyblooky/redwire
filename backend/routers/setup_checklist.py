"""First-run setup checklist (GET /admin/setup-checklist).

The steps a fresh instance needs, each derived from real data: the Security
Center posture checks (default password, admin 2FA, secrets, TLS), the SMTP
settings, FRONTEND_URL / DOMAIN_NAME, and whether there are other users, a
client and an engagement yet. Backups run on the host: the step is done
when scripts/backup.sh recorded a full backup in the last BACKUP_FRESH_DAYS
(utils/backup_marker), or when the viewer marked it done by hand (their own
preferences, like the card's dismissal).

Gated on VIEW_SECURITY_CENTER: the permission that already reads the
posture checks this builds on. Never on a role.
"""

import time
from datetime import datetime, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.permissions import require_global_permission
from database import get_db
from models.auth_settings import AuthSetting
from models.client import Client
from models.engagement import Engagement
from models.permission import Permission
from models.user import User
from schemas.ui_preferences import SetupChecklistResponse
from utils.site_url import frontend_url
from utils.ui_preferences import read_ui_preferences

router = APIRouter(prefix="/admin/setup-checklist", tags=["security-center"])

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", ""}
_FRESH = 30  # seconds
# A full backup newer than this counts as "backups are scheduled" (daily cron + slack).
BACKUP_FRESH_DAYS = 8


def _step(sid: str, title: str, done: bool, detail: str, href: str | None, manual: bool = False) -> dict:
    return {"id": sid, "title": title, "done": done, "detail": detail, "href": href, "manual": manual}


async def _last_full_backup(db: AsyncSession) -> datetime | None:
    """When scripts/backup.sh last recorded a full backup (utils/backup_marker), if ever."""
    try:
        from utils import backup_marker
    except ImportError:  # marker support not in this build: the step is manual only
        return None
    marker = (await backup_marker.read(db)).get(backup_marker.KEY_BACKUP)
    return marker["at"] if marker else None


def _site_url_configured() -> tuple[bool, str]:
    # frontend_url() falls back to https://localhost when neither is set,
    # which the localhost check below treats as not configured.
    raw = frontend_url()
    host = urlparse(raw).hostname or ""
    return host not in _LOCAL_HOSTS, raw


async def build_checklist(db: AsyncSession, user: User) -> dict:
    from routers import security_center

    # The posture cache lives 5 minutes; the checklist re-runs it once it's
    # older than _FRESH so a step fixed a moment ago (2FA turned on, password
    # changed) shows as done when the admin comes back to the dashboard.
    stale = time.monotonic() - security_center._posture_cache["at"] > _FRESH
    posture = {c["id"]: c for c in (await security_center._posture(db, refresh=stale))["checks"]}

    def passed(*ids: str) -> bool:
        return all(posture.get(i, {}).get("status") == "pass" for i in ids)

    def detail(cid: str, ok: str) -> str:
        c = posture.get(cid) or {}
        return ok if c.get("status") == "pass" else (c.get("detail") or "Not checked.")

    # What the mailer itself needs before it sends (utils/email_service):
    # on, a host and a sender address.
    smtp = {s.key: (s.value or "") for s in (await db.execute(
        select(AuthSetting).where(AuthSetting.key.in_(("smtp_enabled", "smtp_host", "smtp_from_email"))))).scalars()}
    smtp_enabled = smtp.get("smtp_enabled", "").lower() == "true"
    smtp_on = smtp_enabled and bool(smtp.get("smtp_host", "").strip()) and bool(smtp.get("smtp_from_email", "").strip())
    smtp_missing = [label for key, label in (("smtp_host", "a server"), ("smtp_from_email", "a sender address"))
                    if not smtp.get(key, "").strip()]

    site_ok, site_url = _site_url_configured()
    active_users = (await db.execute(select(func.count()).select_from(User).where(User.is_active.is_(True)))).scalar_one()
    clients = (await db.execute(select(func.count()).select_from(Client))).scalar_one()
    engagements = (await db.execute(select(func.count()).select_from(Engagement))).scalar_one()
    prefs = read_ui_preferences(user.ui_preferences)
    backups_ack = "backups" in prefs["setup_acknowledged"]
    last_backup = await _last_full_backup(db)
    backups_recent = bool(last_backup and datetime.utcnow() - last_backup < timedelta(days=BACKUP_FRESH_DAYS))

    secret_ids = ("jwt_secret", "vault_encryption_key", "totp_encryption_key")
    steps = [
        _step("default_password", "Change the default admin password", passed("default_password"),
              detail("default_password", "No privileged account uses the default password."), "/profile"),
        _step("admin_mfa", "Turn on two-factor authentication for admins", posture.get("admin_mfa", {}).get("status") != "fail",
              detail("admin_mfa", "Every admin has 2FA."), "/profile"),
        _step("secrets", "Set your own secrets and encryption keys", passed(*secret_ids),
              "JWT secret and vault / 2FA encryption keys are set." if passed(*secret_ids)
              else "One or more of JWT_SECRET, VAULT_ENCRYPTION_KEY, TOTP_ENCRYPTION_KEY is the default or missing.",
              "/admin?tab=security"),
        _step("site_url", "Set the site URL", site_ok,
              f"Links in e-mails and SSO use {site_url}." if site_ok
              else "FRONTEND_URL (or DOMAIN_NAME) in .env is unset or localhost, so e-mailed links point nowhere.",
              "/help?doc=admin#first-time-install"),
        _step("tls_cert", "Install a trusted TLS certificate", passed("tls_cert"),
              detail("tls_cert", "Trusted certificate, not close to expiry."), "/help?doc=admin#tls-and-certificates"),
        _step("smtp", "Configure outgoing e-mail (SMTP)", smtp_on,
              "SMTP is on: password resets and notification e-mails are sent." if smtp_on
              else (f"SMTP is on but has no {' or '.join(smtp_missing)}, so no e-mail is sent."
                    if smtp_enabled else "Without SMTP there are no password-reset or notification e-mails."),
              "/admin?tab=email"),
        _step("invite_team", "Add your team", active_users > 1,
              f"{active_users} active accounts." if active_users > 1 else "You're the only account.", "/admin?tab=users"),
        _step("first_client", "Create your first client", clients > 0,
              f"{clients} client(s)." if clients else "Engagements are grouped under clients.", "/clients"),
        _step("first_engagement", "Create your first engagement", engagements > 0,
              f"{engagements} engagement(s)." if engagements else "No engagements yet.", "/engagements/new"),
        _step("backups", "Schedule backups", backups_ack or backups_recent,
              f"Last full backup {last_backup:%Y-%m-%d %H:%M} UTC." if backups_recent
              else "Marked as done." if backups_ack
              else "Run ./backup.sh --install-cron on the host (daily backup and weekly restore drill). "
                   "It's ticked when a full backup reports in; or mark it done.",
              "/help?doc=admin#backups", manual=True),
    ]
    done = sum(1 for s in steps if s["done"])
    return {"steps": steps, "done": done, "total": len(steps),
            "dismissed": prefs["setup_checklist_dismissed"], "generated_at": datetime.utcnow()}


@router.get("", response_model=SetupChecklistResponse)
async def setup_checklist(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """The first-run setup steps with their done state, for the dashboard card.
    Needs VIEW_SECURITY_CENTER (the posture checks it reads)."""
    await require_global_permission(Permission.VIEW_SECURITY_CENTER, current_user, db)
    return await build_checklist(db, current_user)
