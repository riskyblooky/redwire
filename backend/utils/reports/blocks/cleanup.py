"""Cleanup artifacts: a table, then a detail entry per artifact. Including
this block is what brings cleanup artifacts into a report."""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import DOCUMENT_FORMATS, CommonOptions

kind = 'cleanup'
label = 'Cleanup'
description = 'What the team left on the client systems and whether it was removed.'
needs = ('cleanup',)
formats = DOCUMENT_FORMATS
template = 'cleanup'


class Options(CommonOptions):
    show_table: bool = Field(True, description='The table of artifacts.')
    show_details: bool = Field(True, description='One entry per artifact with its notes.')


def build(v, b):
    from utils.reports.paged.view import strips
    opts = b.get('options') or {}
    items = v.ctx['cleanup']
    if not items and opts.get('hide_when_empty'):
        return None
    block = v.frame(b, template)
    tmark, top, bottom = v.table_mark(items)
    rows, details = [], []
    for i, c in enumerate(items, 1):
        cm = v.mark_of(c)
        rows.append({'title': c['title'], 'mark': cm, 'type': c['type'], 'status': c['status'],
                     'location': c['location'] or 'N/A', 'assets': c['asset_names']})
        if not opts.get('show_details', True) or (v.limit and i > v.limit):
            continue
        meta = [{'label': lbl, 'value': val} for lbl, val in (
            ('TYPE', c['type']), ('STATUS', c['status']), ('LOCATION', c['location']),
            ('ASSETS', c['asset_names'])) if val]
        fields = [{'label': fld['label'].upper(), 'html': v.rich(fld['text'], cm, level=2)}
                  for fld in c['fields'] if (fld.get('text') or '').strip()]
        if meta or fields:
            above, below = strips(cm, v.table_anchors, caption_as=('BOTTOM', 'RIGHT'))
            details.append({'id': v.anchor_for(f'ca-{i}'), 'number': i, 'title': c['title'], 'mark': cm,
                            'meta': meta, 'fields': fields, 'above': above, 'below': below})
    block.update(rows=rows, has_items=bool(items), details=details, table_mark=tmark, above=top, below=bottom,
                 show_table=bool(opts.get('show_table', True)))
    return block
