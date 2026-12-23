"""Detection results: what the client's team saw. A headline ("1 of 4
assessed test cases was detected"), one figure per configured detection
result (Settings: detection results; their labels and order, grouped by
what each means: detected, partially detected, missed, not assessed), and
the test cases grouped by result, each with its ATT&CK techniques, when it
was run and, if wanted, its notes.

Including this block brings test cases into the report, as the test cases
block does. Only the test cases the report holds are counted.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'detection_results'
label = 'Detection results'
description = ('Whether the client\'s team detected each test case: a headline figure per detection result, '
               'then the test cases grouped by result.')
needs = ('testcases',)
formats = (PDF, DOCX, HTML)
template = 'detection_results'

Outcome = Literal['detected', 'partial', 'missed', 'not_assessed']


class Options(CommonOptions):
    outcomes: list[Outcome] = Field(
        default_factory=lambda: ['detected', 'partial', 'missed'],
        description='Which results are listed, by what they mean (each configured result counts as detected, '
                    'partially detected, missed or not assessed). The headline counts every assessed test case.')
    group_by: Literal['result', 'time'] = Field(
        'result', description='One table per detection result, or one table in the order the test cases ran.')
    show_summary: bool = Field(True, description='The headline line and one figure per result.')
    show_table: bool = Field(True, description='The test cases.')
    show_techniques: bool = Field(True, description='The ATT&CK techniques of each test case.')
    show_executed_at: bool = Field(True, description='When each test case was run (UTC).')
    show_notes: bool = Field(False, description='Each test case\'s notes.')


def prepare(doc, spec) -> dict:
    from utils.reports.blocks import records as R
    from utils.status_roles import DEFAULT_DETECTION_RESULTS
    opts = spec.options or {}
    dr = doc.detection_results or DEFAULT_DETECTION_RESULTS
    wanted = set(opts.get('outcomes') or [])
    order = {t.id: i for i, t in enumerate(doc.testcases)}

    counts: dict = {}
    for t in doc.testcases:
        counts[t.detection_key] = counts.get(t.detection_key, 0) + 1
    by_outcome = {o: 0 for o in R.OUTCOMES}
    for t in doc.testcases:
        by_outcome[t.detection_outcome] = by_outcome.get(t.detection_outcome, 0) + 1
    assessed = sum(n for o, n in by_outcome.items() if o != 'not_assessed')

    def row(t) -> dict:
        return {
            'ref': t.ref, 'number': t.number, 'title': t.title,
            'techniques': R.technique_rows(R.technique_ids(doc, 'testcase', t.id), with_names=False)
            if opts.get('show_techniques', True) else [],
            'executed': (f'{R.short_date(t.executed_at)} {R.time_text(t.executed_at)}'
                         if t.executed_at is not None else ''),
            'result': t.detection, 'outcome': t.detection_outcome,
            'cls': R.OUTCOME_CLASS.get(t.detection_outcome, 'rw-out-none'),
            'notes': (getattr(t.src, 'notes', None) or '') if opts.get('show_notes') else '',
            **R.mark_data(t.mark),
        }

    listed = [t for t in doc.testcases if t.detection_outcome in wanted]
    groups = []
    if opts.get('group_by', 'result') == 'result':
        keys = list(dr.keys) + sorted({t.detection_key for t in listed} - set(dr.keys))
        for key in keys:
            items = [t for t in listed if t.detection_key == key]
            if not items:
                continue
            items.sort(key=lambda t: (t.executed_at is None, t.executed_at or 0, order[t.id]))
            groups.append({'label': dr.label(key), 'outcome': dr.outcome(key),
                           'cls': R.OUTCOME_CLASS.get(dr.outcome(key), 'rw-out-none'),
                           'rows': [row(t) for t in items]})
    elif listed:
        listed.sort(key=lambda t: (t.executed_at is None, t.executed_at or 0, order[t.id]))
        groups.append({'label': '', 'outcome': '', 'cls': '', 'rows': [row(t) for t in listed]})

    # One figure per configured result that is a verdict (even at 0: "0
    # detected" is the headline), and "not assessed" ones only when some
    # test case has them.
    tiles = [{'label': dr.label(key), 'value': counts.get(key, 0), 'outcome': dr.outcome(key),
              'cls': R.OUTCOME_CLASS.get(dr.outcome(key), 'rw-out-none')}
             for key in dr.keys if dr.outcome(key) != 'not_assessed' or counts.get(key)]
    detected = by_outcome.get('detected', 0)
    if assessed:
        headline = (f"{detected} of {assessed} assessed test case{'s' if assessed != 1 else ''} "
                    f"{'was' if detected == 1 else 'were'} detected")
        extra = []
        if by_outcome.get('partial'):
            extra.append(f"{by_outcome['partial']} partially")
        if by_outcome.get('missed'):
            extra.append(f"{by_outcome['missed']} not at all")
        headline += (', ' + ' and '.join(extra) if extra else '') + '.'
    else:
        headline = 'No test case has a detection result yet.'
    if by_outcome.get('not_assessed'):
        n = by_outcome['not_assessed']
        headline += f" {n} test case{'s' if n != 1 else ''} {'was' if n == 1 else 'were'} not assessed."
    return {'groups': groups, 'tiles': tiles, 'headline': headline, 'total': len(doc.testcases),
            'assessed': assessed}


def build(v, b):
    opts = b.get('options') or {}
    data = b.get('data') or {}
    if not data.get('total') and opts.get('hide_when_empty'):
        return None
    groups = []
    all_rows = []
    budget = v.limit
    for g in data.get('groups') or []:
        rows = g['rows'][:budget] if budget else g['rows']
        if budget:
            budget = max(0, budget - len(rows))
            if not rows:
                continue
        # The table's mark from the rows' plain marks, before each row's
        # mark becomes its printed form.
        mark, above, below = v.table_mark(rows)
        rows = [{**r, 'mark': v.mark_of(r),
                 'notes_html': v.rich(r['notes'], v.mark_of(r), level=2 if g.get('label') else v.title_level(b))
                 if r.get('notes') else ''} for r in rows]
        groups.append({**g, 'rows': rows, 'table_mark': mark, 'above': above, 'below': below})
        all_rows += rows
    return v.frame(b, template, groups=groups if opts.get('show_table', True) else [],
                   has_items=bool(data.get('total')), tiles=data.get('tiles') or [],
                   headline=data.get('headline') or '', show_table=bool(opts.get('show_table', True)),
                   show_summary=bool(opts.get('show_summary', True)),
                   show_techniques=bool(opts.get('show_techniques', True)),
                   show_executed_at=bool(opts.get('show_executed_at', True)),
                   show_notes=bool(opts.get('show_notes')), agg_above=v.agg_above, agg_below=v.agg_below)
