"""The attack narrative, in one of three modes:

- ``graph``: the whole engagement's attack graph (findings, the test cases
  the report holds, and the operators' chain links), on its own page when
  it is small enough to read on paper. It prints when the report has
  findings and the theme's ``show_attack_graph`` is not off (9.1's overlap
  rule). Needs ``chain`` and ``findings``: test cases appear in the graph
  only when some block brings them into the report;
- ``timeline``: the test cases in the order they were run
  (``TestCase.executed_at``), each with its ATT&CK techniques, whether the
  attack worked, whether the client's team detected it, and the findings
  it led to (linked to it, or the target of one of its chain links). Only
  findings the report holds are named (the disclosure rule); a test case
  is a step only once a result was recorded, and a step whose time was
  never recorded (results entered before times were kept) is listed after
  the dated ones under "Time not recorded". Needs test cases too;
- ``both``: the graph, then the timeline.

The classic PDF and the interactive HTML report print the graph only
(``formats_for``): pre-flight says so for a timeline.
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from utils.reports.blocks.base import HTML, PDF, PDF_CLASSIC, CommonOptions

kind = 'attack_narrative'
label = 'Attack narrative'
description = ('How the attack unfolded: the attack graph, a timeline of the steps with their techniques, '
               'whether each was detected and the findings it led to, or both.')
needs = ('chain', 'findings', 'testcases')
formats = (PDF, PDF_CLASSIC, HTML)
template = 'attack_narrative'


class Options(CommonOptions):
    mode: Literal['graph', 'timeline', 'both'] = Field(
        'graph', description='The attack graph, a timeline of the steps in the order they were run, or both.')
    show_techniques: bool = Field(True, description='Timeline: the ATT&CK techniques of each step.')
    show_detection: bool = Field(True, description='Timeline: whether the client\'s team detected each step.')
    show_findings: bool = Field(True, description='Timeline: the findings each step led to (only findings '
                                                  'this report holds).')
    show_not_executed: bool = Field(False, description='Timeline: also list test cases with no result yet, '
                                                       'after the dated steps.')
    unlinked_findings: Literal['group', 'show', 'hide'] = Field(
        'group', description='Graph: findings linked only to their assets (no test case led to them and they '
                             'are not in the attack chain). Group them into one box per asset, show each '
                             'one, or leave them out. A printed graph fits at most 12 boxes in a column.')


def needs_for(options: dict) -> tuple:
    if (options or {}).get('mode', 'graph') == 'graph':
        return ('chain', 'findings')
    return needs


def formats_for(options: dict) -> tuple:
    return formats if (options or {}).get('mode', 'graph') == 'graph' else (PDF,)


def partial_what(options: dict) -> str:
    return 'the timeline is printed'


def _chain_targets(doc) -> tuple[dict, dict]:
    """Per test case id: the finding ids and the test case ids its chain
    edges lead to (source → target)."""
    to_f: dict = {}
    to_t: dict = {}
    for e in doc.extras.get('chain') or []:
        if e.get('source_type') != 'testcase':
            continue
        if e.get('target_type') == 'finding':
            to_f.setdefault(e['source_id'], set()).add(e['target_id'])
        elif e.get('target_type') == 'testcase':
            to_t.setdefault(e['source_id'], set()).add(e['target_id'])
    return to_f, to_t


def _has_result(t) -> bool:
    from utils.record_lifecycle import testcase_has_result
    return testcase_has_result(getattr(t.src, 'is_executed', None), t.detection_key or None)


def timeline(doc, opts: dict) -> dict:
    """The timeline's steps, dated first (oldest first; ties in test plan
    order), then those with no recorded time."""
    from utils.reports.blocks import records as R
    to_f, to_t = _chain_targets(doc)
    order = {t.id: i for i, t in enumerate(doc.testcases)}
    dated, undated = [], []
    for t in doc.testcases:
        if t.executed_at is not None and _has_result(t):
            dated.append(t)
        elif _has_result(t) or opts.get('show_not_executed'):
            undated.append(t)
    dated.sort(key=lambda t: (t.executed_at, order[t.id]))
    dated_ids = {t.id for t in dated}
    steps = []
    for t in dated + undated:
        when = t.executed_at if t.id in dated_ids else None
        linked = R.tc_findings(doc, t, to_f.get(t.id)) if opts.get('show_findings', True) else []
        # The row prints the linked findings' titles: it carries the highest
        # of its marks and theirs.
        mark = R.highest(doc, [t.mark, *(f.mark for f in linked)])
        led_to = sorted({doc.testcase(x).number for x in to_t.get(t.id, ()) if doc.testcase(x) is not None},
                        key=lambda n: [int(p) for p in n.split('.')])
        steps.append({
            'ref': t.ref, 'number': t.number, 'title': t.title,
            'dated': when is not None, 'day': R.short_date(when), 'time': R.time_text(when),
            'executed': _has_result(t),
            'status': t.status, 'status_label': t.status_label,
            'detection': t.detection,
            'detection_outcome': t.detection_outcome,
            'detection_cls': R.OUTCOME_CLASS.get(t.detection_outcome, 'rw-out-none'),
            'techniques': R.technique_rows(R.technique_ids(doc, 'testcase', t.id))
            if opts.get('show_techniques', True) else [],
            'findings': [R.finding_link(f) for f in linked],
            'led_to': led_to,
            **R.mark_data(mark),
        })
    detected = sum(1 for s in steps if s['executed'] and s['detection_outcome'] == 'detected')
    assessed = sum(1 for s in steps if s['executed'] and s['detection_outcome'] != 'not_assessed')
    first = dated[0].executed_at if dated else None
    last = dated[-1].executed_at if dated else None
    return {'steps': steps, 'undated_from': len(dated), 'detected': detected, 'assessed': assessed,
            'executed': sum(1 for s in steps if s['executed']),
            'span': (f'{R.date_text(first)} to {R.date_text(last)}' if first and last and first.date() != last.date()
                     else R.date_text(first) if first else '')}


def prepare(doc, spec) -> dict:
    opts = spec.options or {}
    if opts.get('mode', 'graph') == 'graph':
        return {}
    return {'timeline': timeline(doc, opts)}


def build(v, b):
    from utils.reports import svg as _svgmod
    from utils.reports.paged.view import _TC_STATUS_CLASS, _svg
    opts = b.get('options') or {}
    mode = opts.get('mode', 'graph')
    graph = None
    too_big = None
    if mode in ('graph', 'both') and v.ctx['findings'] and v.show_graph:
        unlinked = opts.get('unlinked_findings', 'group')
        nodes, edges = _svgmod.fit_attack_graph(v.ctx, v.chain_t, unlinked=unlinked)
        if _svgmod.graph_is_drawable(nodes, edges):
            graph = _svg(_svgmod.graph_svg(nodes, edges, tokens=v.tokens, width=v.width_pt))
        elif len(nodes) >= _svgmod.MIN_GRAPH_NODES:
            # Too tall for a page (it cannot pan or zoom): left out, and the
            # author told why: in the builder's preview on the page, in a
            # generated report as a warning (never printed for the client).
            tallest = _svgmod.tallest_column(nodes, edges)
            hint = {'show': ' Set "Unlinked findings" to "Group by asset" or "Leave out" on this block.',
                    'group': ' Setting "Unlinked findings" to "Leave out" on this block may make it fit.'}.get(unlinked, '')
            too_big = (f'The attack graph was left out: one column has {tallest} boxes and a printed page '
                       f'fits {_svgmod.MAX_GRAPH_ROWS}.{hint} The interactive HTML report always has the graph.')
            v.notes.append(too_big)
    tl = (b.get('data') or {}).get('timeline') if mode in ('timeline', 'both') else None
    preview_note = too_big if v.limit else None     # a block preview (the builder)
    if mode == 'graph' and not graph and not preview_note:
        return None
    if mode != 'graph' and not graph and not (tl and tl['steps']) and opts.get('hide_when_empty'):
        return None
    rows = []
    tmark, top, bottom = v.table_mark([])
    if tl is not None:
        steps = v.limited(tl['steps'])
        tmark, top, bottom = v.table_mark(steps)
        day = None
        for i, s in enumerate(steps):
            head = ''
            if i == tl['undated_from']:
                head = 'Time not recorded'
            elif s['dated'] and s['day'] != day:
                head = s['day']
            if s['dated']:
                day = s['day']
            rows.append({**s, 'head': head, 'mark': v.mark_of(s),
                         'findings': [{**f, 'href': f"#{v.finding_anchor[f['ref']]}"
                                       if v.finding_anchor.get(f['ref']) else ''} for f in s['findings']],
                         'status_cls': _TC_STATUS_CLASS.get(s['status'], 'rw-tc-none')})
    summary = ''
    if tl is not None and tl['steps']:
        parts = [f"{tl['executed']} step{'s' if tl['executed'] != 1 else ''}"]
        if tl['span']:
            parts[0] += f" from {tl['span']}" if ' to ' in tl['span'] else f" on {tl['span']}"
        if opts.get('show_detection', True) and tl['assessed']:
            parts.append(f"{tl['detected']} of {tl['assessed']} assessed detected")
        summary = ' · '.join(parts) + '. Times are UTC.'
    return v.frame(b, template, mode=mode, svg=graph, preview_note=preview_note,
                   timeline=tl is not None, rows=rows, summary=summary,
                   table_mark=tmark, above=top, below=bottom,
                   show_techniques=bool(opts.get('show_techniques', True)),
                   show_detection=bool(opts.get('show_detection', True)),
                   show_findings=bool(opts.get('show_findings', True)))
