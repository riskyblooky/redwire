"""Page reminders: admin-set banner text per page / engagement tab.

A fixed set of slots (stable keys the frontend places with
``<PageReminder slot="…">``); per slot an admin sets an on/off toggle, an
optional title, Markdown text and a tone (info / warning). The whole map is
one JSON value in the AuthSetting KV table, like the template workflow
display. Unset slots take their defaults: the Cleanup tab ships its
long-standing reminder switched on, every other slot is off and empty.

The enabled reminders are read on many pages, so the parsed map is cached
per worker for ``_TTL`` seconds. A write calls ``invalidate()`` on the
worker that handled it; the other worker catches up within the TTL.
"""

from __future__ import annotations

import json
import time

from sqlalchemy import select

from models.auth_settings import AuthSetting, set_auth_setting

SETTING_KEY = "PAGE_REMINDERS"

TONES = ("info", "warning")
TEXT_MAX = 2000
TITLE_MAX = 100

#: slot key → (label, group). Order is the admin list's order.
SLOTS: dict[str, tuple[str, str]] = {
    "engagement.overview": ("Overview", "Engagement tabs"),
    "engagement.findings": ("Findings", "Engagement tabs"),
    "engagement.attack": ("ATT&CK", "Engagement tabs"),
    "engagement.assets": ("Assets", "Engagement tabs"),
    "engagement.testcases": ("Test Cases", "Engagement tabs"),
    "engagement.team": ("Team", "Engagement tabs"),
    "engagement.logs": ("Activity", "Engagement tabs"),
    "engagement.notes": ("Notes", "Engagement tabs"),
    "engagement.vault": ("Vault", "Engagement tabs"),
    "engagement.evidence": ("Evidence", "Engagement tabs"),
    "engagement.cleanup": ("Cleanup", "Engagement tabs"),
    "engagement.reporting": ("Reporting", "Engagement tabs"),
    "page.engagements": ("Engagements", "Pages"),
    "page.findings": ("Findings", "Pages"),
    "page.testcases": ("Test Cases", "Pages"),
    "page.assets": ("Assets", "Pages"),
    "page.remediation": ("Remediation", "Pages"),
    "page.templates": ("Templates", "Pages"),
    "page.infrastructure": ("Infrastructure", "Pages"),
    "page.intelligence": ("Intelligence", "Pages"),
}

_OFF = {"enabled": False, "title": "", "text": "", "tone": "info"}

DEFAULTS: dict[str, dict] = {key: dict(_OFF) for key in SLOTS}
DEFAULTS["engagement.cleanup"] = {
    "enabled": True,
    "title": "Cleanup Reminder",
    "text": ("All artifacts should be cleaned up before engagement close-out. "
             "Document any items that could not be fully removed for the client."),
    "tone": "warning",
}

_TTL = 30.0
_cache: dict = {"at": 0.0, "data": None}


def invalidate() -> None:
    _cache["at"] = 0.0
    _cache["data"] = None


def _merge(stored) -> dict[str, dict]:
    """Defaults overlaid with whatever valid fields the stored JSON holds.
    Unknown slots and garbled fields are ignored."""
    out = {k: dict(v) for k, v in DEFAULTS.items()}
    if not isinstance(stored, dict):
        return out
    for key, v in stored.items():
        if key not in out or not isinstance(v, dict):
            continue
        slot = out[key]
        if isinstance(v.get("enabled"), bool):
            slot["enabled"] = v["enabled"]
        for f, cap in (("title", TITLE_MAX), ("text", TEXT_MAX)):
            if isinstance(v.get(f), str):
                slot[f] = v[f][:cap]
        if v.get("tone") in TONES:
            slot["tone"] = v["tone"]
    return out


async def all_reminders(db) -> dict[str, dict]:
    """Every slot with its current settings (defaults where unset)."""
    row = (await db.execute(select(AuthSetting.value).where(AuthSetting.key == SETTING_KEY))).scalar_one_or_none()
    try:
        stored = json.loads(row) if row else {}
    except (TypeError, ValueError):
        stored = {}
    return _merge(stored)


async def enabled_reminders(db) -> dict[str, dict]:
    """The reminders to show: enabled slots with text, cached per worker."""
    data = _cache["data"]
    if data is None or time.monotonic() - _cache["at"] >= _TTL:
        data = {k: {"title": v["title"], "text": v["text"], "tone": v["tone"]}
                for k, v in (await all_reminders(db)).items()
                if v["enabled"] and v["text"].strip()}
        _cache.update(at=time.monotonic(), data=data)
    return {k: dict(v) for k, v in data.items()}


async def save_reminders(db, reminders: dict[str, dict], user_id: str) -> None:
    """Store the full map (the caller validated it). The caller commits,
    then calls ``invalidate()`` so a read can't re-cache the old value."""
    await set_auth_setting(db, SETTING_KEY, json.dumps(reminders), user_id)
