"""Previous findings: what became of the findings of the client's earlier
engagement(s), as this engagement recorded it (docs/finding-history.md).

An earlier finding is counted under one outcome:

- **Still open / Re-found / Partially fixed**: a finding of this report is
  linked to it with that relation (several links: re-found, then still
  open, then partially fixed). A link whose newer finding the report
  doesn't include (its filters, its selection) is not counted; a *Related*
  link is not an outcome;
- **Fixed / Not retested**: the review of previous findings recorded it
  (``FindingVerification``).

Everything is read from this engagement's own links and verifications and
the snapshot of the older finding each carries (number, title, severity,
marking, its engagement's name and start), so the block reads the same
every time the report is generated, whatever happens to the earlier
engagement since.

The option ``engagement``: ``latest`` (default), the most recent earlier
engagement with something recorded; ``all``, every earlier engagement,
grouped.

The disclosure rule: the figures always print. Rows print only in a layout
with a findings block (a count-only layout prints the figures alone); a
row's "now" column names only findings this report holds. A row is about
the older finding: it carries the older finding's mark (from its
snapshot); the figures carry the engagement default, like key facts.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'previous_findings'
label = 'Previous findings'
description = ("What became of the client's earlier findings: still open, re-found, partially fixed, fixed, "
               'not retested.')
needs = ('findings',)
formats = (PDF, DOCX, HTML)
template = 'previous_findings'

OUTCOMES = ('open', 'refound', 'partial', 'fixed', 'not_retested')
OUTCOME_LABELS = {'open': 'Still open', 'refound': 'Re-found', 'partial': 'Partially fixed', 'fixed': 'Fixed',
                  'not_retested': 'Not retested'}
# The colour each prints in (the retest outcomes' tones).
OUTCOME_TONES = {'open': 'open', 'refound': 'open', 'partial': 'partial', 'fixed': 'fixed',
                 'not_retested': 'removed'}
_FROM_RELATION = {'STILL_OPEN': 'open', 'REFOUND': 'refound', 'PARTIALLY_FIXED': 'partial'}
_FROM_OUTCOME = {'FIXED': 'fixed', 'NOT_TESTED': 'not_retested'}
# Several links to one earlier finding: the strongest wins.
_PRIORITY = {'refound': 0, 'open': 1, 'partial': 2}
EMPTY = 'No findings from earlier engagements were reviewed in this engagement.'


class Options(CommonOptions):
    engagement: Literal['latest', 'all'] = Field(
        'latest', description='The earlier engagement: the latest one with something recorded, or all of them.')
    show_summary: bool = Field(True, description='One figure per outcome.')
    show_table: bool = Field(True, description='One row per earlier finding.')


def picked_ids(doc) -> set:
    """The findings the report counts: those it holds, or in a count-only
    layout every finding picked for it."""
    if getattr(doc, 'count_only', False):
        return {c.id for c in (doc.counted or []) if c.id}
    return {f.id for f in doc.findings}


def _key_date(g: dict):
    d = g.get('date')
    return (d.isoformat() if d is not None else '', g.get('name') or '')


def summarise(history: Optional[dict], picked: set, scope: str = 'latest') -> dict:
    """The earlier findings and their outcomes. ``picked``: ids of the
    findings the report counts. Returns ``{'engagements': [{id, name,
    date}], 'items': [...], 'counts': {outcome: n}}`` with the items of the
    chosen engagement(s), newest engagement first."""
    history = history or {}
    items: dict = {}
    for fid, rows in (history.get('links') or {}).items():
        if fid not in picked:
            continue
        for r in rows:
            out = _FROM_RELATION.get(r.get('relation'))
            if out is None:
                continue
            it = items.get(r['previous'])
            if it is None or it['source'] != 'link':
                it = items[r['previous']] = {**r, 'outcome': out, 'source': 'link', 'newer': []}
            elif _PRIORITY[out] < _PRIORITY[it['outcome']]:
                it['outcome'] = out
            if fid not in it['newer']:
                it['newer'].append(fid)
    for r in history.get('verifications') or []:
        out = _FROM_OUTCOME.get(r.get('outcome'))
        if out is None or r['previous'] in items:
            continue
        items[r['previous']] = {**r, 'outcome': out, 'source': 'verification', 'newer': []}

    groups: dict = {}
    for it in items.values():
        g = groups.setdefault(it['engagement_id'], {'id': it['engagement_id'], 'name': it['engagement_name'],
                                                    'date': it['engagement_date']})
        if g['date'] is None and it['engagement_date'] is not None:
            g['date'] = it['engagement_date']
    ordered = sorted(groups.values(), key=_key_date, reverse=True)
    if scope != 'all':
        ordered = ordered[:1]
    chosen = {g['id'] for g in ordered}
    picked_items = [it for it in items.values() if it['engagement_id'] in chosen]
    rank = {g['id']: i for i, g in enumerate(ordered)}
    picked_items.sort(key=lambda it: (rank[it['engagement_id']], OUTCOMES.index(it['outcome']),
                                      it.get('ref') or '~', (it.get('title') or '').lower(), it['previous']))
    counts = {o: 0 for o in OUTCOMES}
    for it in picked_items:
        counts[it['outcome']] += 1
    return {'engagements': ordered, 'items': picked_items, 'counts': counts}


def variables(doc) -> dict:
    """``history.*`` (utils/reports/variables.py): the counts are over the
    latest earlier engagement with something recorded, except ``repeat``
    (this report's findings reported before, in any earlier engagement). No
    history: no engagement name (the variable has no value), counts 0."""
    from utils.reports.blocks import records as R
    history = (doc.extras or {}).get('history')
    picked = picked_ids(doc)
    s = summarise(history, picked, 'latest')
    c = s['counts']
    first = s['engagements'][0] if s['engagements'] else None
    # Repeat findings: this report's findings reported before, in any
    # earlier engagement (a Related link doesn't make one a repeat).
    links = (history or {}).get('links') or {}
    repeat = sum(1 for fid, rows in links.items()
                 if fid in picked and any(r.get('relation') != 'RELATED' for r in rows))
    return {
        'previous_engagement': first['name'] if first else '',
        'previous_date': R.date_text(first['date']) if first and first['date'] else '',
        'still_open': c['open'], 'refound': c['refound'], 'partially_fixed': c['partial'],
        'fixed': c['fixed'], 'not_retested': c['not_retested'],
        'repeat': repeat,
        'reviewed': sum(c.values()),
    }


def prepare(doc, spec) -> dict:
    from utils.reports.blocks import records as R
    from utils.reports.content import _Marker
    opts = spec.options or {}
    s = summarise((doc.extras or {}).get('history'), picked_ids(doc), opts.get('engagement') or 'latest')
    marker = _Marker(doc.marking)
    held = {f.id: f for f in doc.findings}
    rows = []
    show_rows = not doc.count_only
    multi = len(s['engagements']) > 1
    for it in s['items'] if show_rows else []:
        mark = marker.mark(it.get('classification_level'), it.get('classification_suffix'))
        now = [held[f].ref for f in it['newer'] if f in held]
        rows.append({
            'ref': it.get('ref') or '', 'title': it.get('title') or '', 'severity': it.get('severity') or '',
            'engagement': it['engagement_name'] if multi else '',
            'engagement_id': it['engagement_id'],
            'outcome': it['outcome'], 'outcome_label': OUTCOME_LABELS[it['outcome']],
            'tone': OUTCOME_TONES[it['outcome']], 'now': now, **R.mark_data(mark),
        })
    tiles = [{'key': o, 'label': OUTCOME_LABELS[o], 'value': s['counts'][o], 'tone': OUTCOME_TONES[o]}
             for o in OUTCOMES if s['counts'][o] or o in ('open', 'fixed')]
    engs = [{'name': g['name'], 'date': R.date_text(g['date']) if g['date'] else ''} for g in s['engagements']]
    levels = [marker.mark(it.get('classification_level'), it.get('classification_suffix')).level
              for it in s['items']]
    return {'engagements': engs, 'rows': rows, 'tiles': tiles if s['items'] else [], 'count_only': doc.count_only,
            'total': len(s['items']), 'multi': multi, 'levels': [lv for lv in levels if lv]}


def intro_of(engs: list) -> str:
    if not engs:
        return ''
    if len(engs) == 1:
        e = engs[0]
        return f"Findings of {e['name']}{', started ' + e['date'] if e['date'] else ''}, as reviewed in this engagement."
    return f'Findings of {len(engs)} earlier engagements, as reviewed in this engagement.'


def build(v, b):
    opts = b.get('options') or {}
    data = b.get('data') or {}
    if not data.get('total'):
        if opts.get('hide_when_empty') or not opts.get('show_title', True):
            return None
        return v.frame(b, template, empty=EMPTY, rows=[], tiles=[], intro='', above=[], below=[],
                       agg_above=[], agg_below=[], multi=False)
    raw = v.limited(data.get('rows') or [])
    mark, above, below = v.table_mark(raw)
    rows = [{**r, 'mark': v.mark_of(r)} for r in raw]
    return v.frame(b, template, empty='', rows=rows if opts.get('show_table', True) else [],
                   tiles=(data.get('tiles') or []) if opts.get('show_summary', True) else [],
                   intro=intro_of(data.get('engagements') or []), table_mark=mark, above=above, below=below,
                   agg_above=v.agg_above, agg_below=v.agg_below, multi=bool(data.get('multi')),
                   count_only=bool(data.get('count_only')))
