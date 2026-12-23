"""Fixes that break the attack paths: the smallest set of findings whose fix
breaks every attack path the team used, worked out from the engagement's
attack chain (``utils/reports/attack_paths.py``: starting points are where
an attacker node points into the chain, else its nodes with no incoming
link; objectives are its nodes with no outgoing link).

It prints a headline ("Fixing these 3 findings breaks every attack path
used"), one row per finding to fix (reference, title, severity) with the
paths it breaks, and optionally the chain drawn with those findings
highlighted.

Disclosure: the paths run through findings the report may not hold (left
out by the layout's filters or the selection). Those are never named: in
a path they read "…", in the graph they are left out (their neighbours
joined), and when the smallest set holds one the headline says only that
fixes outside the report are part of it. The paths are computed over the
whole chain all the same, so the advice stays right.

Printed by the PDF, Word and HTML reports (``utils/reports/portable.py``);
Markdown leaves it out with a pre-flight note.
"""
from __future__ import annotations

from pydantic import Field

from utils.reports.blocks.base import DOCX, HTML, PDF, CommonOptions

kind = 'fix_priorities'
label = 'Fixes that break the attack paths'
description = ('The fewest findings whose fix breaks every attack path used, from the attack chain, with '
               'the paths each one breaks.')
needs = ('chain', 'findings')
formats = (PDF, DOCX, HTML)
template = 'fix_priorities'

HIDDEN = '…'


class Options(CommonOptions):
    show_paths: bool = Field(True, description='Under each finding, the attack paths its fix breaks.')
    paths_each: int = Field(5, ge=1, le=20, description='At most this many paths listed under each finding.')
    show_graph: bool = Field(True, description='The attack chain drawn with the findings to fix highlighted '
                                               '(when small enough to read on paper).')


def _plural(n: int, one: str, many: str) -> str:
    return f'{n} {one if n == 1 else many}'


def prepare(doc, spec) -> dict:
    """Plain data for ``build``, worked out in the web worker. Only findings
    the document holds appear here, by reference."""
    from utils.reports import attack_paths as ap
    data = (doc.extras or {}).get('attack_paths') or {}
    edges = [(tuple(e['s']), tuple(e['t'])) for e in data.get('edges') or []]
    if not edges:
        return {'state': 'none'}
    in_doc = {f.id: f for f in doc.findings}
    t_doc = {t.id: t for t in doc.testcases}
    refs = {fid: f.ref for fid, f in in_doc.items()}
    res = ap.min_fix_set(edges, [tuple(e) for e in data.get('entries') or []], data.get('findings') or {},
                         in_document=set(in_doc), refs=refs)

    def token(node) -> str:
        typ, nid = node
        if typ == 'finding':
            return refs.get(nid, HIDDEN)
        if typ == 'testcase':
            return t_doc[nid].ref if nid in t_doc else 'test step'
        return 'credential'

    def path_text(path) -> str:
        out: list = []
        for n in path:
            tok = token(n)
            if tok == HIDDEN and out and out[-1] == HIDDEN:
                continue
            out.append(tok)
        return ' → '.join(out)

    shown = [n for n in res.cut if n[1] in in_doc]
    rows = [{'ref': refs[n[1]], 'count': len(res.breaks.get(n, [])),
             'paths': [path_text(res.paths[i]) for i in res.breaks.get(n, [])]} for n in shown]

    # The chain for the graph: findings the report does not hold are taken
    # out and their neighbours joined, so nothing about them is drawn.
    cut_refs = {r['ref'] for r in rows}
    nodes_all = sorted({n for e in edges for n in e})
    keep = [n for n in nodes_all if not (n[0] == 'finding' and n[1] not in in_doc)]
    succ: dict = {n: set() for n in nodes_all}
    for s, t in edges:
        succ[s].add(t)

    def reach(n, seen) -> set:
        """Kept nodes reached from ``n`` through hidden ones only."""
        out = set()
        for m in succ.get(n, ()):
            if m in seen:
                continue
            seen.add(m)
            if m in keep_set:
                out.add(m)
            else:
                out |= reach(m, seen)
        return out
    keep_set = set(keep)
    ids: dict = {}
    g_nodes = []
    for i, n in enumerate(keep):
        typ, nid = n
        if typ == 'finding':
            ids[n] = refs[nid]
            g_nodes.append({'id': refs[nid], 'type': 'finding', 'ref': refs[nid], 'hl': refs[nid] in cut_refs})
        elif typ == 'testcase' and nid in t_doc:
            ids[n] = t_doc[nid].ref
            g_nodes.append({'id': t_doc[nid].ref, 'type': 'testcase', 'ref': t_doc[nid].ref, 'hl': False})
        else:
            ids[n] = f'n{i}'
            g_nodes.append({'id': ids[n], 'type': 'testcase' if typ == 'testcase' else 'vault_item',
                            'ref': '', 'hl': False})
    g_edges = sorted({(ids[s], ids[t]) for s in keep for t in reach(s, {s})})
    return {
        'state': 'ok', 'rows': rows, 'hidden': any(n[1] not in in_doc for n in res.cut),
        'paths': len(res.paths), 'unbreakable': len(res.unbreakable), 'truncated': res.truncated,
        'sources': len(res.sources), 'targets': len(res.targets),
        'graph': {'nodes': g_nodes, 'edges': [{'s': s, 't': t} for s, t in g_edges]},
    }


def headline(data: dict) -> tuple[str, str]:
    """(the headline, a note) for the prepared data."""
    rows, hidden = data.get('rows') or [], bool(data.get('hidden'))
    n, paths, unbreak = len(rows), int(data.get('paths') or 0), int(data.get('unbreakable') or 0)
    more = 'more than ' if data.get('truncated') else ''
    used = (f"{more}{_plural(paths, 'attack path', 'attack paths')} from "
            f"{_plural(int(data.get('sources') or 0), 'starting point', 'starting points')} to "
            f"{_plural(int(data.get('targets') or 0), 'objective', 'objectives')}")
    every = 'every attack path used' if not unbreak else 'every attack path through a finding'
    if not paths:
        head = 'No attack path runs through a finding, so no fix to a finding breaks one.'
    elif n == 0 and hidden:
        head = ('The attack paths used run through findings outside the scope of this report; '
                'the fixes that break them are not listed here.')
    elif hidden:
        head = (f"Fixing {'this finding' if n == 1 else f'these {n} findings'}, together with fixes outside "
                f"the scope of this report, breaks {every} ({used}).")
    else:
        head = f"Fixing {'this finding' if n == 1 else f'these {n} findings'} breaks {every} ({used})."
    notes = []
    if unbreak:
        notes.append(f"{_plural(unbreak, 'path runs', 'paths run')} through no finding (only test steps and "
                     f"credentials); no fix listed here breaks {'it' if unbreak == 1 else 'them'}.")
    if hidden and n:
        notes.append('The smallest set of fixes also holds findings this report does not cover; they are not '
                     'listed here.')
    return head, ' '.join(notes)


def build(v, b):
    from utils.reports import svg as _svgmod
    from utils.reports.paged.view import _SEVERITIES, _svg
    opts = b.get('options') or {}
    data = b.get('data') or {}
    if data.get('state') != 'ok':
        if opts.get('hide_when_empty'):
            return None
        return v.frame(b, template, empty='No attack paths recorded.', rows=[], head='', note='', svg=None,
                       table_mark=v.marks('', ''), above=[], below=[], show_paths=False)
    by_ref = {f['ref']: f for f in v.ctx['findings']}
    each = int(opts.get('paths_each') or 5)
    rows = []
    for r in data.get('rows') or []:
        f = by_ref.get(r['ref'])
        if f is None:              # not printed (a preview's subset): never named past its ref
            continue
        sev = f['severity'] if f['severity'] in _SEVERITIES else 'INFO'
        rows.append({'ref': r['ref'], 'title': f['title'], 'mark': v.mark_of(f), 'mark_level': f.get('mark_level'),
                     'mark_src': f, 'severity': sev.lower(), 'severity_label': f['severity_label'],
                     'status': f['status_label'], 'count': r['count'],
                     'paths': r['paths'][:each], 'more': max(0, len(r['paths']) - each),
                     'href': f"#{v.finding_anchor[r['ref']]}" if v.finding_anchor.get(r['ref']) else ''})
    tmark, top, bottom = v.table_mark([r['mark_src'] for r in rows])
    head, note = headline(data)
    svg = None
    if opts.get('show_graph', True) and rows:
        g = data.get('graph') or {}
        edges = [{'s': e['s'], 't': e['t'], 'kind': 'chain'} for e in g.get('edges') or []]
        has_in = {e['t'] for e in edges}
        has_out = {e['s'] for e in edges}
        nodes = []
        for n in g.get('nodes') or []:
            role = 'start' if n['id'] not in has_in else 'objective' if n['id'] not in has_out else ''
            if n['type'] == 'finding':
                f = by_ref.get(n['ref']) or {}
                nodes.append({'id': n['id'], 'type': 'finding', 'title': f.get('title') or n['ref'],
                              'ref': n['ref'], 'sev': str(f.get('severity') or 'INFO').upper(), 'hl': n['hl'],
                              'assets': [a.get('name') for a in f.get('assets') or []], 'role': role})
            elif n['type'] == 'testcase':
                t = next((x for x in v.ctx['testcases'] if x['ref'] == n['ref']), None) if n['ref'] else None
                nodes.append({'id': n['id'], 'type': 'testcase', 'title': t['title'] if t else 'Test step',
                              'ref': n['ref'], 'assets': list(t.get('assets') or []) if t else [], 'role': role})
            else:
                nodes.append({'id': n['id'], 'type': 'vault_item', 'title': 'Credential', 'ref': '', 'role': role})
        # Text at its printed size, never shrunk: a chain wider than the page
        # wraps onto further rows (svg.path_figure); too tall, it is left out.
        if len(nodes) >= 2 and edges:
            from utils.reports.blocks.attack_narrative import PORTRAIT_FIG_H_PT, alt_text
            size = v.page_size if v.page_size in PORTRAIT_FIG_H_PT else 'letter'
            drawn = _svgmod.path_figure(
                nodes, edges, tokens=v.tokens, width=v.width_pt, max_height=PORTRAIT_FIG_H_PT[size],
                title='Attack paths, findings to fix highlighted: ' + alt_text(nodes, edges).split(': ', 1)[1])
            svg = _svg(drawn[0]) if drawn else None
    for r in rows:
        r.pop('mark_src', None)
    return v.frame(b, template, empty='', rows=rows, head=head, note=note, svg=svg, table_mark=tmark,
                   above=top, below=bottom, show_paths=bool(opts.get('show_paths', True)))
