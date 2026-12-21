"""Which PDF engine a generation uses (docs/report-engine-weasyprint.md 10.1).

In order:

1. ``PDF_ENGINE_FORCE`` (environment): the operator's kill switch. When set
   to ``reportlab`` or ``weasyprint`` it wins over everything.
2. The request's ``pdf_engine``: anyone who may generate the report may
   pick an engine for one generation (stage 3 of 10.1: the new engine is the
   default and "Classic" stays selectable as a fallback for one release).
3. The site setting ``report.pdf_engine`` (AuthSetting key-value), edited
   with the ``manage_site_settings`` permission; ``weasyprint`` when unset.
   Setting it to ``reportlab`` is the rollback, with no data change.

Web-worker code only (database access).
"""
from __future__ import annotations

import os
from typing import Optional

REPORTLAB = 'reportlab'
WEASYPRINT = 'weasyprint'
ENGINES = (REPORTLAB, WEASYPRINT)
DEFAULT_ENGINE = WEASYPRINT
SETTING_KEY = 'report.pdf_engine'


def forced_engine() -> Optional[str]:
    value = (os.getenv('PDF_ENGINE_FORCE') or '').strip().lower()
    return value if value in ENGINES else None


async def site_engine(db) -> str:
    from sqlalchemy import select
    from models.auth_settings import AuthSetting
    raw = (await db.execute(select(AuthSetting.value).where(AuthSetting.key == SETTING_KEY))).scalar_one_or_none()
    value = (raw or '').strip().lower()
    return value if value in ENGINES else DEFAULT_ENGINE


async def set_site_engine(db, engine: str, user_id: Optional[str]) -> None:
    """Save the site default. The caller commits."""
    from models.auth_settings import set_auth_setting
    if engine not in ENGINES:
        raise ValueError(f'unknown PDF engine {engine!r}')
    await set_auth_setting(db, SETTING_KEY, engine, user_id)


async def resolve_engine(requested: Optional[str], db) -> str:
    """The engine this generation uses (see the module docstring). The
    caller has already checked that the user may generate the report."""
    forced = forced_engine()
    if forced:
        return forced
    if requested in ENGINES:
        return requested
    return await site_engine(db)
