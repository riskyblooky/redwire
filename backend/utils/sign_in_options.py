"""What the sign-in pages may offer: password reset and self-registration.

Backs the public ``GET /auth/sign-in-options``. The answer is two booleans
and nothing else (no SMTP host, no code count). Hiding a link on the login
page is cosmetic; ``/auth/forgot-password`` and ``/auth/register`` keep their
own checks.

- Password reset is available when SMTP is enabled with a host and a from
  address, the same test ``utils.email_service.send_email`` applies before
  it sends anything.
- Registration is available when at least one registration code can still be
  redeemed: active, not expired, and with uses left (the checks
  ``/auth/register`` makes on the code it is given).

The result is cached per worker for a short time so the unauthenticated
endpoint costs at most one small query pair per ``_TTL`` seconds. Writes to
SMTP settings or registration codes call ``invalidate()`` on the worker that
handled them; other workers catch up within the TTL.
"""

from __future__ import annotations

import time
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.auth_settings import AuthSetting
from models.registration_code import RegistrationCode

_TTL = 15.0
_cache: dict = {"at": 0.0, "data": None}


def invalidate() -> None:
    """Drop the cached answer (after an SMTP or registration-code write)."""
    _cache["at"] = 0.0
    _cache["data"] = None


async def _password_reset_available(db: AsyncSession) -> bool:
    rows = await db.execute(
        select(AuthSetting.key, AuthSetting.value).where(
            AuthSetting.key.in_(("smtp_enabled", "smtp_host", "smtp_from_email"))
        )
    )
    cfg = {k: (v or "") for k, v in rows.all()}
    return (
        cfg.get("smtp_enabled", "false").lower() == "true"
        and bool(cfg.get("smtp_host", "").strip())
        and bool(cfg.get("smtp_from_email", "").strip())
    )


async def _registration_available(db: AsyncSession) -> bool:
    now = datetime.utcnow()
    row = await db.execute(
        select(RegistrationCode.id)
        .where(
            RegistrationCode.is_active.is_(True),
            or_(RegistrationCode.expires_at.is_(None), RegistrationCode.expires_at >= now),
            RegistrationCode.used_count < RegistrationCode.max_uses,
        )
        .limit(1)
    )
    return row.first() is not None


async def sign_in_options(db: AsyncSession) -> dict:
    """``{"password_reset_available": bool, "registration_available": bool}``."""
    data = _cache["data"]
    if data is not None and time.monotonic() - _cache["at"] < _TTL:
        return dict(data)
    data = {
        "password_reset_available": await _password_reset_available(db),
        "registration_available": await _registration_available(db),
    }
    _cache.update(at=time.monotonic(), data=data)
    return dict(data)
