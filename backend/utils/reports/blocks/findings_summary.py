"""The findings summary: the severity distribution and a table of findings
(phase 1's table), optionally grouped. Its ``severities`` filter is part of
the disclosure rule (``filters.py``): a finding no finding block admits is
not in the report at all."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field, field_validator

from utils.reports.blocks.base import DOCUMENT_FORMATS, CommonOptions
from utils.reports.blocks.filters import SEVERITIES

kind = 'findings_summary'
label = 'Findings summary'
description = 'Severity distribution and a table of the findings, with the page each starts on.'
needs = ('findings',)
formats = DOCUMENT_FORMATS
template = 'findings_summary'

Severity = Literal['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']
Column = Literal['ref', 'title', 'severity', 'score', 'status', 'assets', 'category', 'page']
COLUMN_LABELS = {'ref': 'REF', 'title': 'TITLE', 'severity': 'SEVERITY', 'score': 'SCORE', 'status': 'STATUS',
                 'assets': 'ASSETS', 'category': 'CATEGORY', 'page': 'PAGE'}


def _dedupe(v):
    seen, out = set(), []
    for x in v or []:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


class Options(CommonOptions):
    columns: list[Column] = Field(['ref', 'title', 'severity', 'score', 'status', 'page'], max_length=8,
                                  description='Table columns, in order. The page column only appears in PDFs.')
    group_by: Optional[Literal['severity', 'status', 'category', 'asset']] = Field(
        None, description='One table per severity, status, category or asset (a finding on two assets is '
                          'listed under both).')
    severities: list[Severity] = Field(list(SEVERITIES), max_length=5,
                                       description='Severities listed. A finding that no findings block shows is '
                                                   'left out of the whole report.')
    show_distribution: bool = Field(True, description='The severity distribution bar above the table.')

    _dd = field_validator('columns', 'severities')(_dedupe)


def _score(f) -> str:
    score = f['score']
    if score['numeric']:
        return '—' if score['value'] is None else f"{score['value']:.1f}"
    return score['outcome'] or '—'


def _groups(rows, findings, by):
    if not by:
        return [{'label': '', 'rows': rows}]
    keyed: dict = {}
    for row, f in zip(rows, findings):
        if by == 'severity':
            keys = [(SEVERITIES.index(f['severity']) if f['severity'] in SEVERITIES else 9, f['severity_label'])]
        elif by == 'status':
            keys = [(0, f['status_label'] or 'Open')]
        elif by == 'category':
            keys = [(0 if f['category'] else 1, f['category'] or 'Uncategorised')]
        else:
            names = [a['name'] for a in f['assets']] or []
            keys = [(0, n) for n in names] or [(1, 'No asset')]
        for k in keys:
            keyed.setdefault(k, []).append(row)
    if by == 'status':
        order = list(keyed)                     # first appearance: report order
    else:
        order = sorted(keyed, key=lambda k: (k[0], str(k[1]).lower()))
    return [{'label': k[1], 'rows': keyed[k]} for k in order]


def build(v, b):
    from utils.reports.paged.view import _STATUS_CLASS, _SEVERITIES, _svg, strips
    from utils.reports import svg as _svgmod
    opts = b.get('options') or {}
    findings = v.findings_for(opts)
    if not findings and opts.get('hide_when_empty'):
        return None
    columns = [c for c in opts.get('columns') or [] if c in COLUMN_LABELS]
    rows = []
    for f in findings:
        fmark = v.mark_of(f)
        sev = f['severity'] if f['severity'] in _SEVERITIES else 'INFO'
        anchor = v.finding_anchor.get(f['ref'])
        rows.append({'ref': f['ref'], 'href': f'#{anchor}' if anchor else '', 'title': f['title'], 'mark': fmark,
                     'severity': sev.lower(), 'severity_label': f['severity_label'], 'score': _score(f),
                     'status': f['status_label'], 'status_cls': _STATUS_CLASS.get(f['status_group'], ''),
                     'assets': f['asset_names'] or '—', 'category': f['category'] or '—'})
    groups = []
    for g in _groups(rows, findings, opts.get('group_by')):
        members = [f for r, f in zip(rows, findings) if r in g['rows']]
        tmark, above, below = v.table_mark(members)
        groups.append({**g, 'mark': tmark, 'above': above, 'below': below})
    sev_rows = v.severity_rows(findings)
    filtered = list(opts.get('severities') or []) != list(SEVERITIES)
    return v.frame(
        b, template, rows=rows, groups=groups,
        columns=[{'key': c, 'label': COLUMN_LABELS[c], 'num': c in ('score', 'page')} for c in columns],
        empty=('No findings match this summary.' if filtered else 'No findings recorded for this engagement.'),
        distribution={'bar': _svg(_svgmod.severity_bar_svg(sev_rows, tokens=v.tokens, width=v.width_pt)),
                      'legend': [{'severity': r['severity'].lower(), 'label': r['label'], 'count': r['count']}
                                 for r in sev_rows],
                      'above': v.agg_above, 'below': v.agg_below} if opts.get('show_distribution', True) else None)
