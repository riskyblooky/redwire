"""Blocks the paged engine lays out, for the interactive HTML and the Word
reports.

The HTML and Word reports print the four old kinds (text, findings, test
cases, cleanup) their own way. Every other block (key facts, the fixes that
break the attack paths, detection results, ATT&CK coverage, retest results,
scope and assets, severity definitions, team, document control, the attack
narrative's timeline, and in Word the risk overview and the attack
narrative's figures) is built exactly as the PDF builds it: the block's own
``prepare`` and ``build`` (``utils/reports/blocks/<kind>.py``) run on the
same job data (``paged/job.build_job`` without staging any file), so what a
block prints, which findings and test cases it names (the disclosure rule),
its options and its marks are the PDF's. Only the look differs.

``build_view`` returns each such block's view model; ``parts`` turns one
into a short list of plain, format-neutral parts that each format renders
its own way (``html_report.py`` + the viewer's ``partsHTML``, and
``word/blocks_docx.py``):

- ``{'t': 'p', 'text', 's'}``: a paragraph; ``s`` is '' / 'lead' / 'muted';
- ``{'t': 'h', 'text', 'mark'}``: a sub-heading;
- ``{'t': 'md', 'md'}``: author markdown (the block's own text, notes);
- ``{'t': 'tiles', 'items': [{value, label, tone, note}], 'mark'}``: figures;
- ``{'t': 'kv', 'rows': [[label, value]], 'mark'}``: a two-column fact table;
- ``{'t': 'table', 'cols': [{label, num}], 'rows', 'mark', 'caption'}``: a
  row is ``{'cells': [...]}`` or a group heading ``{'group', 'sub'}``; a cell
  has ``text`` and optionally ``code`` (monospace text before it), ``tone``,
  ``mark``, ``ref`` (a finding the report holds), ``sub`` (smaller lines
  under it), ``md`` (author markdown), ``muted``, ``num``;
- ``{'t': 'heatmap', 'cols', 'rows', 'mark', 'legend'}``: ATT&CK heat map;
- ``{'t': 'figure', 'svg', 'alt', 'caption', 'mark'}``: an ``svg.py`` figure
  (built from numbers and escaped labels only).

Every text value is plain text, escaped by the format that prints it; a
mark is ``{'token', 'color', 'level'}`` or None. A tone names a colour
(``sev-high``, ``out-missed``, ``tc-pass``, ``ret-fixed``), never a value.

Options the other formats can't honour: ``landscape`` (pages), and
``numbered`` (neither format numbers headings).
"""
from __future__ import annotations

import html as _html
import logging
import re
from types import SimpleNamespace
from typing import Optional

from utils.reports.blocks.base import DOCX, HTML

logger = logging.getLogger(__name__)

# Kinds the formats print through their own templates / views.
TEMPLATE_KINDS = frozenset({'cover', 'contents', 'text', 'findings_summary', 'finding_details', 'test_cases',
                            'cleanup'})
_SEVS = ('critical', 'high', 'medium', 'low', 'info')
_SVG_TITLE = re.compile(r'<title>(.*?)</title>', re.S)


def prints_as_body(item, fmt: str) -> bool:
    """Whether a layout block is printed from its view model in ``fmt``
    (``html`` / ``docx``): not one the format prints its own way, and one
    the kind (as configured) is printed in. The HTML viewer has its own
    risk overview and attack graph; it prints the narrative's timeline."""
    from utils.reports import blocks as _blocks
    if item.kind in TEMPLATE_KINDS:
        return False
    if fmt == HTML and item.kind == 'risk_overview':
        return False
    if fmt == HTML and item.kind == 'attack_narrative' and (item.options or {}).get('mode', 'graph') == 'graph':
        return False
    block = _blocks.get(item.kind)
    return block is not None and fmt in block.formats_of(item.options)


def build_view(doc, theme=None, *, fmt: str, chain_edges=None, chain_vault_items=None, finding_statuses=None,
               layout_name: str = '') -> tuple[dict, object]:
    """``({block index: view model or None}, BlockView)`` for the blocks of
    ``doc`` printed from their view model in ``fmt``. None: the block
    leaves itself out (hide when empty, nothing to draw). A block whose
    build fails is left out and logged, as the paged engine would fail."""
    from utils.reports import blocks as _blocks
    from utils.reports.paged.job import build_job
    from utils.reports.paged.view import BlockView
    want = {i for i, b in enumerate(doc.blocks) if prints_as_body(b, fmt)}
    if not want:
        return {}, None
    gen = SimpleNamespace(doc=doc, theme=theme, layout_name=layout_name or '', finding_statuses=finding_statuses,
                          markdown_image_map={}, storage=None, author='', draft=False,
                          chain_edges=chain_edges or [], chain_vault_items=chain_vault_items or {},
                          limit_items=None)
    job = build_job(gen, None, prepare_only=want)
    v = BlockView(job, {})
    out: dict = {}
    for b in job['paged']['blocks']:
        i = int(str(b['id']).rsplit('-', 1)[1]) - 1
        if i not in want:
            continue
        try:
            out[i] = _blocks.get(b['kind']).build(v, b)
        except Exception:
            logger.exception('%s report: block %s could not be built; it is left out', fmt, b['kind'])
            out[i] = None
    return out, v


# ── marks ───────────────────────────────────────────────────────────────────

def token_levels(doc) -> dict:
    """Portion mark text → its level, for every mark the document holds."""
    out: dict = {}

    def add(m):
        if m is not None and getattr(m, 'token', '') and getattr(m, 'level', None):
            out.setdefault(m.token, m.level)
    for f in doc.findings:
        add(f.mark)
        for e in f.evidence:
            add(e.mark)
    for t in doc.testcases:
        add(t.mark)
        for e in t.evidence:
            add(e.mark)
    for c in doc.cleanup:
        add(c.mark)
    for b in doc.blocks:
        add(b.heading_mark)
        add(b.mark)
    add(doc.structural_mark)
    add(doc.default_mark)
    return out


def _levels_in(obj, tokens: dict, out: list) -> None:
    if isinstance(obj, dict):
        if 'token' in obj and 'cls' in obj and obj.get('token'):
            lv = tokens.get(obj['token'])
            if lv:
                out.append(lv)
        if obj.get('mark_level'):
            out.append(str(obj['mark_level']))
        for v in obj.values():
            _levels_in(v, tokens, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _levels_in(v, tokens, out)


def block_level(doc, item, built, data: Optional[dict] = None) -> Optional[str]:
    """The highest level of anything the block prints or counts: its own
    marks, every mark in its view model, and for the blocks that count
    records they don't list (key facts, detection results, retest results)
    those records. The HTML viewer's "at or below" filter drops the whole
    block above its ceiling (it can't recount a block's figures)."""
    if not doc.marking:
        return None
    levels: list = [doc.default_mark.level, item.mark.level, item.heading_mark.level]
    _levels_in(built, token_levels(doc), levels)
    _levels_in(data or {}, {}, levels)
    if item.kind == 'key_facts':
        levels += [c.level for c in doc.tally]
        levels += [t.mark.level for t in doc.testcases]
    elif item.kind == 'detection_results':
        levels += [t.mark.level for t in doc.testcases]
    elif item.kind == 'fix_priorities':
        # The figure names the findings and test steps on the paths.
        refs = {n.get('ref') for n in ((data or {}).get('graph') or {}).get('nodes') or []}
        refs |= {r.get('ref') for r in (data or {}).get('rows') or []}
        levels += [x.mark.level for x in (*doc.findings, *doc.testcases) if x.ref in refs]
    elif item.kind == 'retest_results':
        from utils.reports.content import _Marker
        mk = _Marker(doc.marking)
        levels += [mk.mark(r.get('classification_level'), r.get('classification_suffix')).level
                   for r in ((doc.extras or {}).get('retest') or {}).get('findings', {}).values()]
        levels += [c.level for c in doc.tally]
    elif item.kind == 'previous_findings':
        # Every earlier finding it counts, and the findings of this report
        # its figures count (the levels prepare() worked out).
        levels += list((data or {}).get('levels') or [])
        levels += [c.level for c in doc.tally]
    elif item.kind in ('key_facts', 'risk_overview') and _counts_history(item):
        levels += _history_levels(doc)
    return doc.marking.highest([lv for lv in levels if lv])


def _counts_history(item) -> bool:
    """A key facts / risk overview block printing the repeat findings
    figure."""
    opts = item.options or {}
    if item.kind == 'risk_overview':
        return bool(opts.get('show_repeat'))
    return any((f or {}).get('figure') == 'repeat' for f in opts.get('facts') or [])


def _history_levels(doc) -> list:
    from utils.reports.blocks.previous_findings import picked_ids
    from utils.reports.content import _Marker
    mk = _Marker(doc.marking)
    picked = picked_ids(doc)
    return [mk.mark(r.get('classification_level'), r.get('classification_suffix')).level
            for fid, rows in (((doc.extras or {}).get('history') or {}).get('links') or {}).items()
            if fid in picked for r in rows if r.get('relation') != 'RELATED']


# ── view model → parts ─────────────────────────────────────────────────────

class _Parts:
    """Converts one block's view model. ``tokens``: mark text → level."""

    def __init__(self, v, tokens: dict, fmt: str):
        self.v = v
        self.tokens = tokens
        self.fmt = fmt

    def mark(self, m) -> Optional[dict]:
        if not m or not m.get('token'):
            return None
        return {'token': m['token'], 'color': m.get('color') or '', 'level': self.tokens.get(m['token'], '')}

    @property
    def agg(self) -> Optional[dict]:
        return self.mark(self.v.default_mark)

    @staticmethod
    def p(text: str, s: str = '') -> dict:
        return {'t': 'p', 'text': text, 's': s}

    @staticmethod
    def figure(svg, caption: str = '', mark=None) -> Optional[dict]:
        if not svg:
            return None
        svg = str(svg)
        m = _SVG_TITLE.search(svg)
        alt = _html.unescape(m.group(1)) if m else caption
        return {'t': 'figure', 'svg': svg, 'alt': alt, 'caption': caption, 'mark': mark}

    def intro(self, item) -> list:
        text = (item.content or '').strip()
        return [{'t': 'md', 'md': item.content}] if text else []


def _sev_tone(sev: str) -> str:
    s = str(sev or '').lower()
    return f'sev-{s}' if s in _SEVS else ''


def _key_facts(P, b, item) -> list:
    items = [{'value': str(t['value']), 'label': t['label'], 'tone': _sev_tone(t['key'])}
             for t in b.get('tiles') or []]
    return [{'t': 'tiles', 'items': items, 'mark': P.agg}] if items else []


def _fix_priorities(P, b, item) -> list:
    if b.get('empty'):
        return [P.p(b['empty'], 'muted')]
    out = [P.p(b['head'], 'lead')]
    if b.get('note'):
        out.append(P.p(b['note'], 'muted'))
    if b.get('rows'):
        rows = []
        for r in b['rows']:
            sub = []
            if b.get('show_paths'):
                sub = list(r.get('paths') or [])
                if r.get('more'):
                    sub.append(f"and {r['more']} more")
            rows.append({'cells': [
                {'text': '', 'code': r['ref'], 'ref': r['ref']},
                {'text': r['title'], 'mark': P.mark(r['mark']), 'sub': sub},
                {'text': r['severity_label'], 'tone': _sev_tone(r['severity'])},
                {'text': str(r['count']), 'num': True}]})
        out.append({'t': 'table', 'cols': [{'label': 'Ref'}, {'label': 'Finding'}, {'label': 'Severity'},
                                           {'label': 'Paths', 'num': True}],
                    'rows': rows, 'mark': P.mark(b.get('table_mark'))})
    fig = P.figure(b.get('svg'))
    if fig:
        out.append(fig)
    return out


def _detection_results(P, b, item) -> list:
    if not b.get('has_items'):
        return [P.p('No test cases recorded.', 'muted')]
    out = []
    if b.get('show_summary'):
        if b.get('headline'):
            out.append(P.p(b['headline'], 'lead'))
        tiles = [{'value': str(t['value']), 'label': t['label'], 'tone': f"out-{t['outcome']}"}
                 for t in b.get('tiles') or []]
        if tiles:
            out.append({'t': 'tiles', 'items': tiles, 'mark': P.agg})
    cols = [{'label': '#'}, {'label': 'Test case'}]
    if b.get('show_techniques'):
        cols.append({'label': 'Techniques'})
    if b.get('show_executed_at'):
        cols.append({'label': 'Run (UTC)'})
    cols.append({'label': 'Result'})
    for g in b.get('groups') or []:
        if g.get('label'):
            out.append({'t': 'h', 'text': f"{g['label']} ({len(g['rows'])})", 'mark': None,
                        'tone': f"out-{g['outcome']}" if g.get('outcome') else ''})
        rows = []
        for r in g['rows']:
            cells = [{'text': '', 'code': r['number']},
                     {'text': r['title'], 'mark': P.mark(r['mark']),
                      **({'md': r['notes']} if b.get('show_notes') and (r.get('notes') or '').strip() else {})}]
            if b.get('show_techniques'):
                cells.append({'text': '', 'code': ', '.join(t['id'] for t in r.get('techniques') or [])})
            if b.get('show_executed_at'):
                cells.append({'text': r.get('executed') or '—'})
            cells.append({'text': r['result'], 'tone': f"out-{r['outcome']}"})
            rows.append({'cells': cells})
        out.append({'t': 'table', 'cols': cols, 'rows': rows, 'mark': P.mark(g.get('table_mark'))})
    if b.get('show_table') and not b.get('groups'):
        out.append(P.p('No test case has one of the listed results.', 'muted'))
    return out


_HEAT_LEGEND = [('out-detected', 'Detected'), ('out-partial', 'Partially detected'), ('out-missed', 'Not detected'),
                ('out-not_assessed', 'Not assessed')]


def _attack_coverage(P, b, item) -> list:
    if not b.get('has_items'):
        return [P.p('No ATT&CK techniques are mapped to the findings or test cases in this report.', 'muted')]
    out = [P.p(b['summary'])] if b.get('summary') else []
    tactics = b.get('tactics') or []
    if b.get('style') == 'heatmap':
        rows = []
        for i in range(int(b.get('rows_max') or 0)):
            row = []
            for t in tactics:
                r = t['rows'][i] if i < len(t['rows']) else None
                row.append({'id': r['id'], 'name': r.get('name') or '', 'label': r['outcome_label'],
                            'tone': f"out-{r['outcome']}", 'mark': P.mark(r['mark'])} if r else None)
            rows.append(row)
        out.append({'t': 'heatmap', 'cols': [t['name'] for t in tactics], 'rows': rows,
                    'mark': P.mark(b.get('table_mark')), 'legend': [list(x) for x in _HEAT_LEGEND]})
        return out
    cols = [{'label': 'Technique'}]
    if b.get('show_findings'):
        cols.append({'label': 'Findings', 'num': True})
    if b.get('show_tests'):
        cols += [{'label': 'Tests', 'num': True}, {'label': 'Detection'}]
    if b.get('show_refs'):
        cols.append({'label': 'Records'})
    rows = []
    for t in tactics:
        rows.append({'group': t['name'], 'sub': t.get('id') or ''})
        for r in t['rows']:
            cells = [{'text': r.get('name') or '', 'code': r['id'], 'mark': P.mark(r['mark'])}]
            if b.get('show_findings'):
                cells.append({'text': str(r['findings']), 'num': True})
            if b.get('show_tests'):
                cells.append({'text': str(r['tests']), 'num': True})
                if r['tests']:
                    n = r['detected'] + r['partial'] + r['missed']
                    det = r['outcome_label'] + (f" ({r['detected']}/{r['partial']}/{r['missed']})" if n > 1 else '')
                    cells.append({'text': det, 'tone': f"out-{r['outcome']}"})
                else:
                    cells.append({'text': '—'})
            if b.get('show_refs'):
                cells.append({'text': r.get('refs') or ''})
            rows.append({'cells': cells})
    out.append({'t': 'table', 'cols': cols, 'rows': rows, 'mark': P.mark(b.get('table_mark')),
                'caption': 'Detection counts read detected / partially / not detected.' if b.get('show_tests') else ''})
    return out


def _retest_results(P, b, item) -> list:
    if not b.get('baseline'):
        return [P.p(b.get('message') or '', 'muted')]
    out = [P.p(b['intro'])] if b.get('intro') else []
    tiles = [{'value': str(t['value']), 'label': t['label'], 'tone': f"ret-{t['key']}"} for t in b.get('tiles') or []]
    if tiles:
        out.append({'t': 'tiles', 'items': tiles, 'mark': P.agg})
    if b.get('rows'):
        rows = []
        for r in b['rows']:
            sub_title = [r['assets']] if b.get('show_assets') and r.get('assets') else []
            title = ({'text': r['title'], 'mark': P.mark(r['mark']), 'sub': sub_title} if r.get('in_document')
                     else {'text': 'Not in this report', 'muted': True, 'mark': P.mark(r['mark']), 'sub': sub_title})
            rows.append({'cells': [
                {'text': '', 'code': r['ref'], 'sub': [f"was {r['was']}"] if r.get('was') else [],
                 **({'ref': r['ref']} if r.get('in_document') else {})},
                title,
                {'text': str(r['severity']).title(), 'tone': _sev_tone(r['severity'])} if r.get('severity')
                else {'text': ''},
                {'text': r['then']}, {'text': r['now']},
                {'text': r['outcome_label'], 'tone': f"ret-{r['outcome']}",
                 'sub': [r['detail']] if r.get('detail') else []}]})
        out.append({'t': 'table', 'cols': [{'label': 'Ref'}, {'label': 'Finding'}, {'label': 'Severity'},
                                           {'label': 'At baseline'}, {'label': 'Now'}, {'label': 'Outcome'}],
                    'rows': rows, 'mark': P.mark(b.get('table_mark'))})
    return out


def _previous_findings(P, b, item) -> list:
    if b.get('empty'):
        return [P.p(b['empty'], 'muted')]
    out = [P.p(b['intro'])] if b.get('intro') else []
    tiles = [{'value': str(t['value']), 'label': t['label'], 'tone': f"ret-{t['tone']}"} for t in b.get('tiles') or []]
    if tiles:
        out.append({'t': 'tiles', 'items': tiles, 'mark': P.agg})
    if b.get('rows'):
        rows = []
        for r in b['rows']:
            now = r.get('now') or []
            rows.append({'cells': [
                {'text': '' if r.get('ref') else '—', 'code': r.get('ref') or ''},
                {'text': r['title'], 'mark': P.mark(r['mark']),
                 'sub': [r['engagement']] if b.get('multi') and r.get('engagement') else []},
                {'text': str(r['severity']).title(), 'tone': _sev_tone(r['severity'])} if r.get('severity')
                else {'text': ''},
                {'text': r['outcome_label'], 'tone': f"ret-{r['tone']}"},
                ({'text': '', 'code': ', '.join(now), 'ref': now[0]} if len(now) == 1
                 else {'text': '', 'code': ', '.join(now)} if now else {'text': '—'})]})
        out.append({'t': 'table', 'cols': [{'label': 'Ref'}, {'label': 'Earlier finding'}, {'label': 'Severity'},
                                           {'label': 'Outcome'}, {'label': 'Now'}],
                    'rows': rows, 'mark': P.mark(b.get('table_mark'))})
    return out


def _scope_assets(P, b, item) -> list:
    out = P.intro(item)
    if not b.get('rows'):
        return out + [P.p('No assets recorded.', 'muted')]
    cols = b.get('columns') or []
    rows = [{'cells': [({'text': '', 'code': cell} if cols[i]['key'] == 'identifier' and cell else {'text': cell})
                       for i, cell in enumerate(r)]} for r in b['rows']]
    out.append({'t': 'table', 'cols': [{'label': c['label'].capitalize()} for c in cols], 'rows': rows,
                'mark': P.agg})
    return out


def _severity_definitions(P, b, item) -> list:
    out = P.intro(item)
    cols = [{'label': 'Severity'}] + ([{'label': 'Score'}] if b.get('show_scores') else []) + [{'label': 'Meaning'}]
    rows = []
    for r in b.get('rows') or []:
        cells = [{'text': r['label'], 'tone': _sev_tone(r['severity'])}]
        if b.get('show_scores'):
            cells.append({'text': r['range']})
        cells.append({'text': r['text']})
        rows.append({'cells': cells})
    out.append({'t': 'table', 'cols': cols, 'rows': rows, 'mark': P.agg})
    return out


def _team(P, b, item) -> list:
    out = P.intro(item)
    if not b.get('rows'):
        return out + [P.p('No team members assigned.', 'muted')]
    cols = [{'label': 'Name'}] + ([{'label': 'Role'}] if b.get('show_role') else []) + \
        ([{'label': 'E-mail'}] if b.get('show_email') else [])
    rows = [{'cells': [{'text': r['name']}] + ([{'text': r['role']}] if b.get('show_role') else [])
             + ([{'text': r['email']}] if b.get('show_email') else [])} for r in b['rows']]
    out.append({'t': 'table', 'cols': cols, 'rows': rows, 'mark': P.agg})
    return out


def _document_control(P, b, item) -> list:
    cur = b.get('current') or {}
    kv = [[lbl, cur[k]] for k, lbl in (('reference', 'Reference'), ('version', 'Version')) if cur.get(k)]
    kv.append(['Date', cur.get('date') or ''])
    kv += [[lbl, cur[k]] for k, lbl in (('status', 'Status'), ('approved_by', 'Approved by')) if cur.get(k)]
    out = [{'t': 'kv', 'rows': kv, 'mark': P.agg}]
    if b.get('history'):
        cols = [{'label': 'Version'}, {'label': 'Date'}]
        if b.get('show_status'):
            cols.append({'label': 'Status'})
        cols += [{'label': 'Reference'}, {'label': 'Note'}]
        if b.get('show_issuer'):
            cols.append({'label': 'Issued by'})
        if b.get('show_hash'):
            cols.append({'label': 'SHA-256'})
        rows = []
        for r in b['history']:
            cells = [{'text': r.get('version') or '—'}, {'text': r.get('date') or ''}]
            if b.get('show_status'):
                cells.append({'text': r.get('status') or '—'})
            cells += [{'text': r.get('reference') or ''}, {'text': r.get('label') or ''}]
            if b.get('show_issuer'):
                cells.append({'text': r.get('issuer') or ''})
            if b.get('show_hash'):
                cells.append({'text': '', 'code': (r['sha256'] + '…') if r.get('sha256') else '—'})
            rows.append({'cells': cells})
        out.append({'t': 'h', 'text': 'Version history', 'mark': P.mark(P.v.structural)})
        out.append({'t': 'table', 'cols': cols, 'rows': rows, 'mark': P.agg})
    if b.get('reviews'):
        cols = [{'label': 'Version'}, {'label': 'Reviewer'}, {'label': 'Verdict'}, {'label': 'Date'}]
        rows = [{'cells': [{'text': r.get('version') or '—'}, {'text': r.get('name') or ''},
                           {'text': r.get('verdict') or ''}, {'text': r.get('date') or ''}]}
                for r in b['reviews']]
        out.append({'t': 'h', 'text': 'Reviews', 'mark': P.mark(P.v.structural)})
        out.append({'t': 'table', 'cols': cols, 'rows': rows, 'mark': P.agg})
    return out


def _timeline(P, b) -> list:
    if not b.get('rows'):
        return [P.p('No steps recorded: no test case has a result yet.', 'muted')]
    out = [P.p(b['summary'])] if b.get('summary') else []
    cols = [{'label': 'Time'}, {'label': 'Step'}, {'label': 'Result'}]
    if b.get('show_detection'):
        cols.append({'label': 'Detection'})
    rows = []
    for r in b['rows']:
        if r.get('head'):
            rows.append({'group': r['head'], 'sub': ''})
        sub = []
        if b.get('show_techniques') and r.get('techniques'):
            sub.append(' · '.join(f"{t['id']} {t['name']}".strip() for t in r['techniques']))
        if b.get('show_findings') and r.get('findings'):
            sub.append('Led to ' + '; '.join(f"{f['ref']} {f['title']} ({str(f['severity']).title()})"
                                             for f in r['findings']))
        if r.get('led_to'):
            sub.append('Then test case ' + ', '.join(r['led_to']))
        cells = [{'text': r.get('time') or '—'},
                 {'text': r['title'], 'code': r['number'], 'mark': P.mark(r['mark']), 'sub': sub},
                 {'text': r['status_label'], 'tone': f"tc-{r['status']}"}]
        if b.get('show_detection'):
            cells.append({'text': r['detection'], 'tone': f"out-{r['detection_outcome']}"})
        rows.append({'cells': cells})
    out.append({'t': 'table', 'cols': cols, 'rows': rows, 'mark': P.mark(b.get('table_mark'))})
    return out


def _others_line(b) -> list:
    if not b.get('others'):
        return []
    text = b['others']
    if b.get('others_link'):
        text += f" See {b['others_link']['title']}."
    return [{'t': 'p', 'text': text, 's': 'muted'}]


def _attack_narrative(P, b, item) -> list:
    out: list = []
    if P.fmt != HTML:
        fig = P.figure(b.get('svg'))
        if fig:
            out.append(fig)
        if b.get('no_path'):
            out += [P.p(b['no_path'], 'muted')] + _others_line(b)
        figures = b.get('figures') or []
        for i, f in enumerate(figures):
            if i == 0 and b.get('intro'):
                out.append(P.p(b['intro'], 'muted'))
            cap = ' '.join(x for x in (f.get('label') or '', f.get('caption') or '') if x)
            fig = P.figure(f.get('svg'), cap, P.mark(f.get('mark')))
            if fig:
                out.append(fig)
        if figures:
            out += _others_line(b)
        if b.get('timeline') and (b.get('svg') or figures):
            out.append({'t': 'h', 'text': 'Timeline', 'mark': P.mark(P.v.structural)})
    if b.get('timeline'):
        out += _timeline(P, b)
    return out


def _risk_overview(P, b, item) -> list:
    tiles = [{'value': b['rating'], 'label': 'Overall risk posture', 'note': b.get('rating_note') or '',
              'tone': _sev_tone(b.get('rating_sev'))}]
    tiles += [{'value': str(t['value']), 'label': t['label'], 'tone': ''} for t in b.get('tiles') or []]
    out = [{'t': 'tiles', 'items': tiles, 'mark': P.agg}]
    donut = P.figure(b.get('donut'))
    if donut:
        out.append(donut)
    legend = b.get('legend') or []
    if legend:
        out.append(P.p(' · '.join(f"{r['count']} {r['label']}" for r in legend)))
    exposure = P.figure(b.get('exposure'))
    if exposure:
        out += [P.p('Exposure by asset', 'lead'), exposure]
    return out


_CONVERT = {
    'key_facts': _key_facts, 'fix_priorities': _fix_priorities, 'detection_results': _detection_results,
    'attack_coverage': _attack_coverage, 'retest_results': _retest_results, 'scope_assets': _scope_assets,
    'previous_findings': _previous_findings,
    'severity_definitions': _severity_definitions, 'team': _team, 'document_control': _document_control,
    'attack_narrative': _attack_narrative, 'risk_overview': _risk_overview,
}


def parts(doc, item, built: dict, v, fmt: str, tokens: Optional[dict] = None) -> list:
    """One block's parts (module docstring) from its view model."""
    fn = _CONVERT.get(item.kind)
    if fn is None or not built:
        return []
    return fn(_Parts(v, tokens if tokens is not None else token_levels(doc), fmt), built, item)


def body_title(item) -> str:
    """The heading a block prints (none when *Show title* is off); not
    numbered (the HTML and Word reports number no heading)."""
    from utils.reports import blocks as _blocks
    if not (item.options or {}).get('show_title', True):
        return ''
    block = _blocks.get(item.kind)
    return item.title or (block.label if block else '')


def layout_bodies(doc, theme=None, *, fmt: str, chain_edges=None, chain_vault_items=None, finding_statuses=None,
                  layout_name: str = '') -> dict:
    """``{block index: {'parts', 'level'}}`` for every block of ``doc``
    printed from its view model in ``fmt``; a block that leaves itself out
    is not in it."""
    built, v = build_view(doc, theme, fmt=fmt, chain_edges=chain_edges, chain_vault_items=chain_vault_items,
                          finding_statuses=finding_statuses, layout_name=layout_name)
    if not built:
        return {}
    tokens = token_levels(doc)
    data_of = {int(str(b['id']).rsplit('-', 1)[1]) - 1: b.get('data') for b in v.paged['blocks']}
    out = {}
    for i, model in built.items():
        if not model:
            continue
        item = doc.blocks[i]
        try:
            ps = parts(doc, item, model, v, fmt, tokens)
        except Exception:
            logger.exception('%s report: block %s could not be converted; it is left out', fmt, item.kind)
            continue
        out[i] = {'parts': ps, 'level': block_level(doc, item, model, data_of.get(i))}
    return out
