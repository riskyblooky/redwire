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


class PinLimitReached(Exception):
    """pin_add on a full pin list."""


def apply_ui_preference_ops(prefs: dict, ops) -> dict:
    """Apply POST /users/me/preferences/ops operations (schemas.ui_preferences.UiPreferencesOp) to
    ``prefs`` (read_ui_preferences shape) and return the new dict. Each op is
    idempotent against the stored list: adding a pinned item, removing or
    moving one that isn't there, and the like, change nothing."""
    pins = [dict(p) for p in prefs["pins"]]
    collapsed = set(prefs["collapsed_sections"])

    def find(kind, key):
        return next((i for i, p in enumerate(pins) if p["kind"] == kind and p["key"] == key), None)

    for op in ops:
        kind = op.op
        if kind == "pin_add":
            item = op.item
            if find(item.kind, item.key) is not None:
                continue
            if len(pins) >= MAX_PINS:
                raise PinLimitReached(f"You can pin up to {MAX_PINS} items; unpin one first.")
            pins.append(item.model_dump(exclude_none=True))
        elif kind == "pin_remove":
            i = find(op.kind, op.key)
            if i is not None:
                pins.pop(i)
        elif kind == "pin_relabel":
            i = find(op.kind, op.key)
            if i is None:
                continue
            pin = dict(pins[i], label=op.label)
            if "engagement_name" in op.model_fields_set:
                pin.pop("engagement_name", None)
                if op.engagement_name and pin["kind"] not in ("nav", "engagement"):
                    pin["engagement_name"] = op.engagement_name
            pins[i] = pin
        elif kind == "pin_move":
            i = find(op.kind, op.key)
            if i is None:
                continue
            if op.after is not None:
                if (op.after.kind, op.after.key) == (op.kind, op.key) or find(op.after.kind, op.after.key) is None:
                    continue
            item = pins.pop(i)
            dest = 0 if op.after is None else find(op.after.kind, op.after.key) + 1
            pins.insert(dest, item)
        elif kind == "section_collapse":
            (collapsed.add if op.collapsed else collapsed.discard)(op.section)
    # Re-validated on the way out (drops anything malformed, de-duplicates).
    return read_ui_preferences({**prefs, "pins": pins, "collapsed_sections": list(collapsed)})
