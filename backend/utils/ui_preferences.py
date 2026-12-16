"""Read users.ui_preferences into its response shape.

The column is JSON written only through PUT /users/me/preferences, but a
row from an older build (or a hand edit) can hold anything: whatever doesn't
parse is dropped here rather than failing the read."""

from __future__ import annotations

import re

from pydantic import ValidationError

from schemas.ui_preferences import (
    DEFAULT_QUICK_ACTIONS, MAX_PINS, MAX_QUICK_ACTIONS, QUICK_ACTION_IDS, SIDEBAR_SECTIONS, VERSION_PATTERN,
    VERSION_STR, PinnedItem,
)

_VERSION = re.compile(VERSION_PATTERN)


def read_ui_preferences(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    pins, seen = [], set()
    for p in raw.get("pins") or []:
        try:
            item = PinnedItem.model_validate(p)
        except (ValidationError, TypeError, ValueError):
            continue
        if (item.kind, item.key) in seen:
            continue
        seen.add((item.kind, item.key))
        pins.append(item.model_dump(exclude_none=True))
    ack = [a for a in (raw.get("setup_acknowledged") or []) if a == "backups"]
    seen_version = raw.get("changelog_seen_version")
    if not (isinstance(seen_version, str) and len(seen_version) <= VERSION_STR and _VERSION.fullmatch(seen_version)):
        seen_version = None
    collapsed = raw.get("collapsed_sections")
    collapsed = collapsed if isinstance(collapsed, list) else []
    paging = raw.get("list_paging")
    quick = raw.get("dashboard_quick_actions")
    if isinstance(quick, list):
        # Known ids only, once each, at most three; never saved: the default pair.
        quick = list(dict.fromkeys(q for q in quick if isinstance(q, str) and q in QUICK_ACTION_IDS))
        quick = quick[:MAX_QUICK_ACTIONS]
    else:
        quick = list(DEFAULT_QUICK_ACTIONS)
    return {
        "pins": pins[:MAX_PINS],
        "setup_checklist_dismissed": raw.get("setup_checklist_dismissed") is True,
        "setup_acknowledged": sorted(set(ack)),
        "changelog_seen_version": seen_version,
        # Known ids only, in sidebar order, once each.
        "collapsed_sections": [s for s in SIDEBAR_SECTIONS if s in collapsed],
        "list_paging": paging if paging in ("pages", "infinite") else "pages",
        "dashboard_quick_actions": quick,
    }
