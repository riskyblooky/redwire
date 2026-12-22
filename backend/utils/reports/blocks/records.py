"""Helpers the phase 4 blocks share (attack narrative timeline, detection
results, ATT&CK coverage, retest results): marks as plain data, dates,
ATT&CK technique ids of the records the document holds.

``prepare`` side only (the web worker, with the ReportDocument): what it
returns is plain data the render process builds from.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Iterable, Optional

# Detection outcome → the CSS class the paged templates colour it with
# (blocks.css: the same colours as the test case verdicts and statuses).
OUTCOME_CLASS = {'detected': 'rw-out-good', 'partial': 'rw-out-part', 'missed': 'rw-out-bad',
                 'not_assessed': 'rw-out-none'}
OUTCOME_LABELS = {'detected': 'Detected', 'partial': 'Partially detected', 'missed': 'Not detected',
                  'not_assessed': 'Not assessed'}
OUTCOMES = ('detected', 'partial', 'missed', 'not_assessed')


def mark_data(mark) -> dict:
    """A content.Mark as the plain keys rows carry (``mark``, ``mark_color``,
    ``mark_level``), which ``BlockView.mark_of`` / ``table_mark`` read."""
    from utils.reports.word.context import _mark_color
    return {'mark': mark.token or '', 'mark_color': _mark_color(mark) if mark.token else '',
            'mark_level': mark.level or ''}


def highest(doc, marks: Iterable):
    """The highest-ranked of some marks (content.Mark), carrying its suffix."""
    return doc.table_mark(list(marks))


def date_text(d) -> str:
    """"December 12, 2026", as the report prints dates."""
    if not isinstance(d, (date, datetime)):
        return ''
    return f'{d:%B} {d.day}, {d:%Y}'


def short_date(d) -> str:
    """"Dec 12, 2026"."""
    if not isinstance(d, (date, datetime)):
        return ''
    return f'{d:%b} {d.day}, {d:%Y}'


def time_text(d) -> str:
    """"14:05" (stored times are UTC)."""
    return f'{d:%H:%M}' if isinstance(d, datetime) else ''


def technique_ids(doc, kind: str, record_id) -> list[str]:
    """The ATT&CK technique ids of one finding / test case (``kind``),
    normalised, in id order (``doc.extras['techniques']``,
    ``block_inputs._techniques``)."""
    from utils.attack_catalogue import normalise
    raw = ((doc.extras.get('techniques') or {}).get(kind) or {}).get(record_id) or []
    return sorted({t for t in (normalise(x) for x in raw) if t})


def technique_rows(ids: Iterable[str], with_names: bool = True) -> list[dict]:
    """``[{id, name}]`` for printing: the catalogue's name, '' when unknown
    or not wanted."""
    from utils.attack_catalogue import technique_name
    return [{'id': t, 'name': technique_name(t) if with_names else ''} for t in ids]


def finding_link(f) -> dict:
    """A finding the document holds, as a reference a block prints."""
    return {'ref': f.ref, 'title': f.title, 'severity': f.severity}


def tc_findings(doc, t, chain_targets: Optional[set] = None) -> list[dict]:
    """The findings a test case led to: those linked to it and those its
    chain edges point at, **only findings the document holds** (the
    disclosure rule: a finding the layout leaves out is not named, nor
    counted)."""
    seen, out = set(), []
    for lf in t.findings:
        f = next((x for x in doc.findings if x.ref == lf.ref), None)
        if f is not None and f.id not in seen:
            seen.add(f.id)
            out.append(f)
    for fid in sorted(chain_targets or (), key=str):
        f = doc.finding(fid)
        if f is not None and f.id not in seen:
            seen.add(f.id)
            out.append(f)
    order = {f.id: i for i, f in enumerate(doc.findings)}
    out.sort(key=lambda f: order.get(f.id, 0))
    return out
