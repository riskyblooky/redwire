"""Read users.ui_preferences into its response shape.

The column is JSON written only through PUT /users/me/preferences, but a
row from an older build (or a hand edit) can hold anything: whatever doesn't
parse is dropped here rather than failing the read."""

from __future__ import annotations

from pydantic import ValidationError

from schemas.ui_preferences import MAX_PINS, PinnedItem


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
        pins.append(item.model_dump())
    ack = [a for a in (raw.get("setup_acknowledged") or []) if a == "backups"]
    return {
        "pins": pins[:MAX_PINS],
        "setup_checklist_dismissed": raw.get("setup_checklist_dismissed") is True,
        "setup_acknowledged": sorted(set(ack)),
    }
