"""The write path for a layout's (or a layout template's) section list.

The API takes a list of sections; each is a block (``block_type`` +
``options``). Old clients send only ``section_type``: ``normalise`` gives
every item a block type (``legacy.derive_payload``), and a list that is old
style throughout and names none of the layout's sections (a new layout from
an old client, a JSON import from before blocks) is expanded exactly as the
migration expanded stored layouts, cover / contents / overview / graph
included, so it prints what it printed before.

Options are validated against the block's model (unknown keys are an error)
and stored as sent, without defaults. ``section_type`` is derived from the
block type. Raises ``BlockOptionsError`` (a ValueError) with a message for
the API's 422; no database access here (content_ref_id existence is the
caller's check).
"""
from __future__ import annotations

from typing import Any, Iterable, Optional

from utils.reports import blocks
from utils.reports.blocks import legacy

_FIELDS = ('id', 'block_type', 'section_type', 'title', 'content', 'sort_order', 'options', 'content_ref_id',
           'classification_level', 'classification_suffix', 'page_break_before')
# Sent or not: only these are "kept from the stored section when not sent".
_OPTIONAL = ('block_type', 'options', 'content_ref_id')


def _item(s: Any) -> dict:
    if isinstance(s, dict):
        return {k: s[k] for k in _FIELDS if k in s}
    sent = getattr(s, 'model_fields_set', None)
    out = {}
    for k in _FIELDS:
        if not hasattr(s, k):
            continue
        if k in _OPTIONAL and sent is not None and k not in sent:
            continue
        out[k] = getattr(s, k)
    return out


def _stored(row: Any) -> dict:
    return {'block_type': getattr(row, 'block_type', None) or 'text', 'options': getattr(row, 'options', None),
            'content_ref_id': getattr(row, 'content_ref_id', None)}


def normalise(items: Iterable[Any], existing_rows: Iterable[Any] = ()) -> list[dict]:
    """The section list to store, in order: dicts with every column, sort
    order renumbered 0..n-1 (the items are taken in ``sort_order`` then list
    order). ``existing_rows``: the layout's current sections (an item naming
    one keeps its block type, options and library link unless it sends
    them)."""
    existing = {r.id: _stored(r) for r in existing_rows if getattr(r, 'id', None)}
    raw = [_item(s) for s in items]
    order = sorted(range(len(raw)), key=lambda i: (raw[i].get('sort_order') or 0, i))
    raw = [raw[i] for i in order]
    for d in raw:
        d['section_type'] = legacy._value(d.get('section_type')) or None

    old_style = all(not d.get('block_type') for d in raw)
    names_existing = any(d.get('id') in existing for d in raw if d.get('id'))
    if raw and old_style and not names_existing:
        derived = legacy.expand_rows(raw)
    else:
        derived = legacy.derive_payload(raw, existing)

    out: list[dict] = []
    seen: set = set()
    for i, d in enumerate(derived):
        kind = str(d.get('block_type') or 'text')
        opts = blocks.validate_options(kind, d.get('options'))
        ref = d.get('content_ref_id') or None
        if ref and kind != 'text':
            raise blocks.BlockOptionsError(
                f"Only a text block can link a content library item (content_ref_id); '{d.get('title') or kind}' "
                f"is a {blocks.get(kind).label} block.")
        sid = d.get('id') or None
        if sid in seen:              # the details half of an expanded findings section
            sid = None
        if sid:
            seen.add(sid)
        out.append({
            'id': sid, 'block_type': kind, 'section_type': legacy.section_type_for(kind),
            'title': d.get('title') or '', 'content': d.get('content') or '', 'sort_order': i,
            'options': opts or None, 'content_ref_id': ref,
            'classification_level': d.get('classification_level'),
            'classification_suffix': d.get('classification_suffix'),
            'page_break_before': d.get('page_break_before'),
        })
    return out


def apply(row: Any, d: dict, *, marking: bool = True) -> Any:
    """Copy a normalised section dict onto a section row."""
    from models.report_layout import SectionType
    row.block_type = d['block_type']
    row.section_type = SectionType(d['section_type']) if d['section_type'] else None
    row.title = d['title']
    row.content = d['content']
    row.sort_order = d['sort_order']
    row.options = d['options']
    row.content_ref_id = d['content_ref_id']
    if marking:
        row.classification_level = d.get('classification_level')
        row.classification_suffix = d.get('classification_suffix')
        row.page_break_before = d.get('page_break_before')
    return row


def copy_fields(src: Any) -> dict:
    """A stored section's block columns, to copy into another section
    (layout ↔ template)."""
    return {'block_type': getattr(src, 'block_type', None) or 'text',
            'section_type': getattr(src, 'section_type', None), 'title': src.title,
            'content': src.content or '', 'sort_order': src.sort_order,
            'options': getattr(src, 'options', None), 'content_ref_id': getattr(src, 'content_ref_id', None),
            'classification_level': getattr(src, 'classification_level', None),
            'classification_suffix': getattr(src, 'classification_suffix', None),
            'page_break_before': getattr(src, 'page_break_before', None)}


def missing_content_refs(sections: Iterable[dict], known: Optional[set]) -> list[str]:
    refs = {d['content_ref_id'] for d in sections if d.get('content_ref_id')}
    return sorted(refs - set(known or ()))
