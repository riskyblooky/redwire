"""Retest results: the findings of an earlier *issued* report of this
engagement (the baseline) compared with where they stand now.

The baseline is the option ``baseline``: ``latest_issued`` (default) is the
most recently issued report that recorded the finding numbers it printed
(``EngagementReport.finding_numbers``; uploaded reports record none), or
the id of one issued report. With none, pre-flight says why (for the
author); the document leaves the block out, or prints its heading and "There
is no earlier report to compare with" when it has a heading and
``hide_when_empty`` is off.

One row per finding the baseline printed, in its number order, then the
findings new since:

- **number**: the finding's reference in this report, else the number the
  baseline printed (they are the same unless an issue moved it);
- **then**: its status when the baseline was issued, as the client read it:
  the status before the first status change recorded after the issue
  (``version_history``), else its status now when it has not changed since
  (``Finding.status_changed_at``); unknown ("—") when it changed with no
  record of the change;
- **now** and the **outcome**:
  - deleted, or in an excluded status (Withdrawn) → *No longer reported*;
  - status in the *remediated* report group → *Fixed*;
  - in the *accepted* group → *Risk accepted*;
  - otherwise, when some affected asset is marked remediated
    (``finding_assets.remediated``) → *Partially fixed* (n of m assets);
  - otherwise → *Still open*;
- a finding in this report the baseline did not print → *New since the
  baseline*.

The disclosure rule: a row names a finding (title, severity, assets) only
when this report holds it. A baseline finding the layout or the selection
leaves out prints its number and statuses only, and nothing at all with
``only_in_document``; a finding new since the baseline is listed only when
this report holds it. A count-only layout (no finding block: a letter made
of text, key facts and this block) prints the summary figures only, never a
row (``blocks/filters.py``: no number, no title). Every baseline finding's
mark counts towards the banner (``content.build_report_document``).
"""
from __future__ import annotations

from typing import Optional

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'retest_results'
label = 'Retest results'
description = ('The findings of an earlier issued report compared with now: fixed, partially fixed, still open, '
               'risk accepted, and the findings new since.')
needs = ('findings', 'reports')
formats = (PDF, DOCX, HTML)
template = 'retest_results'

LATEST = 'latest_issued'
OUTCOME_LABELS = {'fixed': 'Fixed', 'partial': 'Partially fixed', 'open': 'Still open',
                  'accepted': 'Risk accepted', 'removed': 'No longer reported', 'new': 'New since the baseline'}
SUMMARY_ORDER = ('fixed', 'partial', 'open', 'accepted', 'removed', 'new')
NO_BASELINE = 'No issued report to compare with.'
# What the document prints instead (a heading of its own, hide_when_empty off).
CLIENT_NO_BASELINE = 'There is no earlier report to compare with.'


class Options(CommonOptions):
    baseline: str = Field(
        LATEST, pattern=r'^(latest_issued|[0-9a-fA-F-]{36})$',
        description='The issued report to compare with: latest_issued (the most recent issued report that '
                    'numbered its findings and is not itself a retest), or the id of an issued report of this '
                    'engagement.')
    show_summary: bool = Field(True, description='One figure per outcome.')
    show_table: bool = Field(True, description='One row per finding.')
    show_assets: bool = Field(True, description='Each finding\'s affected assets and when each was fixed.')
    show_new: bool = Field(True, description='Findings new since the baseline.')
    only_in_document: bool = Field(False, description='Only rows for findings this report holds (the figures '
                                                      'still count every finding of the baseline).')


def choose_baseline(baselines: list, option: Optional[str]) -> tuple[Optional[dict], str]:
    """(baseline, '') or (None, why): the issued report a retest block
    compares with. ``baselines``: issued reports oldest first, each with
    ``id`` and ``numbers``."""
    option = option or LATEST
    if option == LATEST:
        # Skip earlier retests (their saved settings say so): a retest
        # compares with the last full report, never with a retest letter.
        with_numbers = [b for b in baselines if b.get('numbers') and not b.get('retest')]
        if with_numbers:
            return with_numbers[-1], ''
        if baselines:
            return None, (f'{NO_BASELINE} The issued reports of this engagement recorded no finding numbers '
                          f'(uploaded, or saved before numbers were kept).')
        return None, f'{NO_BASELINE} Issue a report of this engagement first.'
    chosen = next((b for b in baselines if b.get('id') == option), None)
    if chosen is None:
        return None, f'{NO_BASELINE} The chosen report is not an issued report of this engagement.'
    if not chosen.get('numbers'):
        return None, f'{NO_BASELINE} The chosen report recorded no finding numbers.'
    return chosen, ''


def baseline_name(b: dict) -> str:
    ver = b.get('version') or ''
    ver = f'v{ver}' if ver[:1].isdigit() else ver
    ident = ' '.join(p for p in (b.get('reference') or '', ver) if p)
    return b.get('label') or ident or b.get('layout_name') or 'the earlier report'


def status_at(cur: Optional[dict], when) -> Optional[str]:
    """A finding's status at ``when`` (module docstring), None if unknown."""
    if cur is None or when is None:
        return None
    for ch in cur.get('status_changes') or []:
        if ch.get('at') is not None and ch['at'] > when:
            return ch.get('before')
    changed = cur.get('status_changed_at')
    if changed is None or changed <= when:
        return cur.get('status')
    return None


def outcome_of(cur: Optional[dict], statuses) -> str:
    if cur is None or cur.get('status') in statuses.excluded:
        return 'removed'
    group = statuses.report_group(cur.get('status'))
    if group == 'remediated':
        return 'fixed'
    if group == 'accepted':
        return 'accepted'
    if any(a.get('remediated') for a in cur.get('assets') or []):
        return 'partial'
    return 'open'


def _assets_text(cur: Optional[dict]) -> str:
    from utils.reports.blocks import records as R
    out = []
    for a in (cur or {}).get('assets') or []:
        if a.get('remediated'):
            when = R.short_date(a.get('remediated_at'))
            out.append(f"{a['name']}: fixed{(' ' + when) if when else ''}")
        else:
            out.append(f"{a['name']}: open")
    return ' · '.join(out)


def compare(doc, opts: dict) -> dict:
    from utils.reports.blocks import records as R
    from utils.reports.content import _Marker, finding_ref, ref_width
    from utils.status_roles import DEFAULT_FINDING_STATUSES
    data = doc.extras.get('retest') or {}
    base, why = choose_baseline(data.get('baselines') or [], opts.get('baseline'))
    if base is None:
        return {'baseline': None, 'message': why}
    statuses = doc.finding_statuses or DEFAULT_FINDING_STATUSES
    now = data.get('findings') or {}
    marker = _Marker(doc.marking)
    numbers = base['numbers']
    width = max([ref_width(numbers.values()), *(len(f.ref) - 1 for f in doc.findings)])
    counts = {o: 0 for o in SUMMARY_ORDER}
    rows = []
    show_rows = not doc.count_only
    for fid, n in sorted(numbers.items(), key=lambda kv: (kv[1], kv[0])):
        cur = now.get(fid)
        outcome = outcome_of(cur, statuses)
        counts[outcome] += 1
        item = doc.finding(fid)
        if not show_rows or (item is None and opts.get('only_in_document')):
            continue
        then = status_at(cur, base.get('issued_at'))
        printed = finding_ref(n, width)
        # Out of the document: the number it has for good, else the one
        # the baseline printed (the same unless its issue moved it).
        own = finding_ref(cur['report_number'], width) if cur and cur.get('report_number') else printed
        detail = ''
        if outcome == 'partial':
            assets = cur.get('assets') or []
            fixed = sum(1 for a in assets if a.get('remediated'))
            detail = f'{fixed} of {len(assets)} asset{"s" if len(assets) != 1 else ""}'
        if item is not None:
            mark = item.mark
        elif cur is not None:
            mark = marker.mark(cur.get('classification_level'), cur.get('classification_suffix'))
        else:
            mark = marker.mark(None, None)
        rows.append({
            'ref': item.ref if item is not None else own,
            'was': printed if item is not None and item.ref != printed else '',
            'in_document': item is not None,
            'title': item.title if item is not None else '',
            'severity': item.severity if item is not None else '',
            'then': statuses.report_label(then) if then else '—',
            'now': (statuses.report_label(cur.get('status')) if cur is not None else 'Deleted'),
            'outcome': outcome, 'outcome_label': OUTCOME_LABELS[outcome], 'detail': detail,
            'assets': _assets_text(cur) if item is not None and opts.get('show_assets', True) else '',
            **R.mark_data(mark),
        })
    new_ids = ([c.id for c in (doc.counted or []) if c.id not in numbers] if doc.count_only
               else [f.id for f in doc.findings if f.id not in numbers])
    counts['new'] = len(new_ids) if opts.get('show_new', True) else 0
    if show_rows and opts.get('show_new', True):
        for f in doc.findings:
            if f.id in numbers:
                continue
            rows.append({'ref': f.ref, 'was': '', 'in_document': True, 'title': f.title, 'severity': f.severity,
                         'then': '—', 'now': f.status_label, 'outcome': 'new',
                         'outcome_label': OUTCOME_LABELS['new'], 'detail': '',
                         'assets': ', '.join(a.name for a in f.assets) if opts.get('show_assets', True) else '',
                         **R.mark_data(f.mark)})
    issued = base.get('issued_at')
    return {'baseline': {'name': baseline_name(base), 'date': R.date_text(issued), 'id': base.get('id')},
            'message': '', 'rows': rows, 'count_only': doc.count_only, 'total': len(numbers),
            'tiles': [{'key': o, 'label': OUTCOME_LABELS[o] if o != 'new' else 'New', 'value': counts[o]}
                      for o in SUMMARY_ORDER if counts[o] or o in ('fixed', 'open')]}


def prepare(doc, spec) -> dict:
    return compare(doc, spec.options or {})


def build(v, b):
    opts = b.get('options') or {}
    data = b.get('data') or {}
    if not data.get('baseline'):
        # Why there is none ("Issue a report of this engagement first") is
        # for the author: pre-flight says it (no_baseline). The client's
        # document never carries it: the block is left out, or, when it
        # prints its heading and hide_when_empty is off, a neutral line.
        if opts.get('hide_when_empty') or not opts.get('show_title', True):
            return None
        return v.frame(b, template, baseline=None, message=CLIENT_NO_BASELINE, rows=[],
                       tiles=[], above=[], below=[], agg_above=[], agg_below=[])
    raw = v.limited(data.get('rows') or [])
    mark, above, below = v.table_mark(raw)
    rows = [{**r, 'mark': v.mark_of(r)} for r in raw]
    base = data['baseline']
    return v.frame(b, template, baseline=base, message='', rows=rows if opts.get('show_table', True) else [],
                   tiles=(data.get('tiles') or []) if opts.get('show_summary', True) else [],
                   count_only=bool(data.get('count_only')), table_mark=mark, above=above, below=below,
                   agg_above=v.agg_above, agg_below=v.agg_below, show_assets=bool(opts.get('show_assets', True)),
                   intro=f"Compared with {base['name']}, issued {base['date']}." if base.get('date')
                   else f"Compared with {base['name']}.")
