"""ATT&CK coverage: the MITRE ATT&CK techniques the findings and test cases
of this report are mapped to, by tactic, as a table (tactic → technique,
with the number of findings and test cases and how many of the tests were
detected) or as a heat map (one column per tactic, one cell per technique,
coloured by whether its tests were detected).

Only records the report holds count (the disclosure rule: a finding the
layout leaves out adds nothing, not even a technique). Technique names and
tactics come from the local ATT&CK catalogue (``utils/attack_catalogue.py``,
the dataset the app uses); an id it doesn't know is listed under "Other".
A technique in several tactics is listed under each, as ATT&CK does.

A technique's outcome, from the test cases mapped to it that have a
detection verdict: every one detected → detected; every one missed →
missed; anything else → partially detected; no verdict (or only findings)
→ not assessed.

Including the block brings test cases into the report (``needs``).
"""
from __future__ import annotations

from typing import Literal

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'attack_coverage'
label = 'ATT&CK coverage'
description = ('The MITRE ATT&CK techniques of the findings and test cases, by tactic: a table with counts and '
               'detection, or a heat map.')
needs = ('findings', 'testcases')
formats = (PDF, DOCX, HTML)
template = 'attack_coverage'

OTHER = 'Other'


class Options(CommonOptions):
    style: Literal['table', 'heatmap'] = Field('table', description='A table by tactic, or a heat map with one '
                                                                     'column per tactic.')
    sources: list[Literal['findings', 'testcases']] = Field(
        default_factory=lambda: ['findings', 'testcases'],
        description='What the techniques come from: findings, test cases or both.')
    show_names: bool = Field(True, description='Technique names next to their ids.')
    show_refs: bool = Field(False, description='Table: the findings and test cases mapped to each technique.')
    all_tactics: bool = Field(False, description='Heat map: a column for every tactic, also those with no '
                                                 'technique.')


def technique_outcome(outcomes: list[str]) -> str:
    verdicts = [o for o in outcomes if o != 'not_assessed']
    if not verdicts:
        return 'not_assessed'
    if all(o == 'detected' for o in verdicts):
        return 'detected'
    if all(o == 'missed' for o in verdicts):
        return 'missed'
    return 'partial'


def coverage(doc, opts: dict) -> dict:
    """``{tactics: [{id, name, techniques: [...]}], totals}`` in kill-chain
    order, unknown techniques last under "Other"."""
    from utils import attack_catalogue as cat
    from utils.reports.blocks import records as R
    sources = set(opts.get('sources') or [])
    tech: dict = {}

    def entry(tid):
        return tech.setdefault(tid, {'id': tid, 'name': cat.technique_name(tid), 'findings': [], 'tests': [],
                                     'outcomes': [], 'marks': []})
    if 'findings' in sources:
        for f in doc.findings:
            for tid in R.technique_ids(doc, 'finding', f.id):
                e = entry(tid)
                e['findings'].append(f.ref)
                e['marks'].append(f.mark)
    if 'testcases' in sources:
        for t in doc.testcases:
            for tid in R.technique_ids(doc, 'testcase', t.id):
                e = entry(tid)
                e['tests'].append(t.number)
                e['outcomes'].append(t.detection_outcome)
                e['marks'].append(t.mark)

    def row(e) -> dict:
        outs = e['outcomes']
        outcome = technique_outcome(outs)
        return {'id': e['id'], 'name': e['name'] if opts.get('show_names', True) else '',
                'findings': len(e['findings']), 'tests': len(e['tests']),
                'detected': outs.count('detected'), 'partial': outs.count('partial'),
                'missed': outs.count('missed'),
                'refs': ', '.join(e['findings'] + e['tests']),
                'outcome': outcome, 'outcome_label': R.OUTCOME_LABELS[outcome],
                'cls': R.OUTCOME_CLASS[outcome],
                **R.mark_data(R.highest(doc, e['marks']))}

    tactics = []
    for tac in cat.tactics():
        rows = [row(e) for tid, e in sorted(tech.items()) if tac['id'] in cat.technique_tactics(tid)]
        if rows or opts.get('all_tactics'):
            tactics.append({'id': tac['id'], 'name': tac['name'], 'rows': rows})
    other = [row(e) for tid, e in sorted(tech.items()) if not cat.technique_tactics(tid)]
    if other:
        tactics.append({'id': '', 'name': OTHER, 'rows': other})
    all_outcomes = [technique_outcome(e['outcomes']) for e in tech.values()]
    return {'tactics': tactics,
            'techniques': len(tech),
            'tactic_count': sum(1 for t in tactics if t['rows'] and t['id']),
            'by_outcome': {o: all_outcomes.count(o) for o in R.OUTCOMES},
            'mark': R.mark_data(R.highest(doc, [m for e in tech.values() for m in e['marks']]))}


def prepare(doc, spec) -> dict:
    return coverage(doc, spec.options or {})


def build(v, b):
    opts = b.get('options') or {}
    data = b.get('data') or {}
    if not data.get('techniques') and opts.get('hide_when_empty'):
        return None
    style = opts.get('style', 'table')
    tactics = []
    every = []
    for t in data.get('tactics') or []:
        every += t['rows']
        tactics.append({**t, 'rows': [{**r, 'mark': v.mark_of(r)} for r in t['rows']]})
    # A table: its highest row mark (strips) and per-row marks. A heat map
    # is a figure of the same records: the same mark, as strips.
    mark, above, below = v.table_mark(every)
    n = data.get('techniques') or 0
    bo = data.get('by_outcome') or {}
    summary = ''
    if n:
        summary = (f"{n} technique{'s' if n != 1 else ''} across {data.get('tactic_count', 0)} "
                   f"tactic{'s' if data.get('tactic_count', 0) != 1 else ''}")
        parts = [f"{bo[o]} {lbl}" for o, lbl in (('detected', 'detected'), ('partial', 'partially detected'),
                                                ('missed', 'not detected')) if bo.get(o)]
        if parts:
            summary += ': ' + ', '.join(parts)
        summary += '.'
    rows_max = max((len(t['rows']) for t in tactics), default=0)
    return v.frame(b, template, style=style, tactics=tactics, summary=summary, has_items=bool(n),
                   table_mark=mark, above=above, below=below, rows_max=rows_max,
                   show_refs=bool(opts.get('show_refs')), show_names=bool(opts.get('show_names', True)),
                   show_tests='testcases' in (opts.get('sources') or []),
                   show_findings='findings' in (opts.get('sources') or []))
