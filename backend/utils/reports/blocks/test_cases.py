"""The test plan: a summary line and table, then one entry per test case in
tree order. Including this block is what brings test cases into a report."""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import DOCUMENT_FORMATS, CommonOptions

kind = 'test_cases'
label = 'Test cases'
description = 'The test plan: what was tried, whether the attack worked, whether it was detected.'
needs = ('testcases',)
formats = DOCUMENT_FORMATS
template = 'testcases'


class Options(CommonOptions):
    show_table: bool = Field(True, description='The summary line and table.')
    show_details: bool = Field(True, description='One entry per test case with its fields.')


def build(v, b):
    from utils.reports.content import testcase_summary_line
    from utils.reports.paged.view import _TC_STATUS_CLASS, strips
    opts = b.get('options') or {}
    ctx = v.ctx
    items = ctx['testcases']
    if not items and opts.get('hide_when_empty'):
        return None
    block = v.frame(b, template)
    tmark, top, bottom = v.table_mark(items)
    rows, details = [], []
    show_det = bool(ctx['counts']['shows_detection'])
    shown = v.limited(items) if opts.get('show_details', True) else []
    anchors = {t['ref']: v.anchor_for(f"tc-{t['ref']}") for t in shown}
    for t in items:
        tm = v.mark_of(t)
        depth = min(int(t['depth']), 6)
        rows.append({'ref': t['ref'], 'number': t['number'], 'depth': depth, 'title': t['title'],
                     'mark': tm, 'category': t['category'], 'status': t['status_label'],
                     'status_cls': _TC_STATUS_CLASS.get(t['status'], 'rw-tc-none'),
                     'detection': t['detection'], 'findings': t['finding_refs'],
                     'href': f"#{anchors[t['ref']]}" if t['ref'] in anchors else ''})
    for t in shown:
        tm = v.mark_of(t)
        depth = min(int(t['depth']), 6)
        meta = []
        if t['category']:
            meta.append({'label': 'CATEGORY', 'value': t['category']})
        if show_det and t['detection']:
            meta.append({'label': 'DETECTION', 'value': t['detection']})
        if t['asset_names']:
            meta.append({'label': 'ASSETS', 'value': t['asset_names']})
        if t['findings']:
            meta.append({'label': 'DISCOVERED FINDINGS', 'value': ', '.join(
                f"{lf['ref']} {lf['title']} ({lf['severity'].title()})".strip() for lf in t['findings'])})
        above, below = strips(tm, v.table_anchors, caption_as=('BOTTOM', 'RIGHT'))
        details.append({
            'id': anchors[t['ref']], 'number': t['number'], 'title': t['title'], 'mark': tm,
            'depth': depth, 'status': t['status_label'],
            'status_cls': _TC_STATUS_CLASS.get(t['status'], 'rw-tc-none'), 'meta': meta,
            'fields': [{'label': fld['label'].upper(), 'html': v.rich(fld['text'], tm)}
                       for fld in t['fields'] if (fld.get('text') or '').strip()],
            'above': above, 'below': below,
        })
    summary = testcase_summary_line(ctx['counts']['testcases'])
    if show_det:
        c = ctx['counts']['testcases']
        summary += f" · {c['detected']} detected · {c['partial']} partially detected · {c['missed']} not detected"
    block.update(rows=rows if opts.get('show_table', True) else [], has_items=bool(items), details=details,
                 table_mark=tmark, above=top, below=bottom, show_detection=show_det,
                 summary=summary if rows else '', show_table=bool(opts.get('show_table', True)))
    return block
