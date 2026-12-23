"""The attack narrative, in one of three modes:

- ``graph``: a figure of the attack, in one of two views (``view``):

  - ``path`` (the default): the attack path only. The path is the attack
    chain (the operators' chain links between test cases, findings and
    vault items), plus, for each test case on it, the findings it led to
    (linked to it) that are not on the chain themselves. Where it starts
    and ends is ``attack_paths.endpoints``, as for the fixes block: a start
    is a node an attacker node points into (else, in a part of the chain no
    attacker node points into, a node with no incoming link); an objective
    is a node with no outgoing link. Each weakly connected part of the
    chain is one figure (one attack path), numbered with the document's
    figures and captioned from the data ("From X to Y in 4 hours. 2 of 3
    steps were not detected. Fixing F01 breaks this path."): each step
    shows its time and whether it was detected, a finding its severity
    and the asset it is on, and the findings ``attack_paths.min_fix_set``
    picks carry "FIX". Everything else is one line under the figure
    ("5 other findings are not part of an attack path. See Summary of
    findings."). With no chain at all, the test cases linked to findings
    are the paths (test case → the findings it led to). With nothing to
    draw the block is left out, as the old graph was (``both``: one line
    above the timeline says why; the builder's preview says why too).

    Text is never scaled down (``svg.path_figure``): a path of more than
    three columns gets a landscape page of its own, one wider than a
    landscape page wraps onto a second row, and one too tall for its page
    is split into one figure per objective, then folds the findings off
    the chain into their step's box; at most ``MAX_FIGURES`` figures (the
    largest paths, in the order they happened), the rest counted in a
    line. Needs ``chain`` and ``findings`` like the old graph: the steps
    (test cases) are drawn only when some block brings test cases into the
    report (a test cases block, the timeline, detection results); without
    them the path is joined over its test cases, findings only, as a
    layout without test cases never prints one;
  - ``everything``: the whole engagement's attack graph (findings, the test
    cases the report holds, assets and the operators' chain links), on its
    own page when it is small enough to read on paper (``unlinked_findings``
    applies to this view only). Needs ``chain`` and ``findings``: test
    cases appear only when some block brings them into the report.

  It prints when the theme's ``show_attack_graph`` is not off (9.1's
  overlap rule);
- ``timeline``: the test cases in the order they were run
  (``TestCase.executed_at``), each with its ATT&CK techniques, whether the
  attack worked, whether the client's team detected it, and the findings
  it led to (linked to it, or the target of one of its chain links). Only
  findings the report holds are named (the disclosure rule); a test case
  is a step only once a result was recorded, and a step whose time was
  never recorded (results entered before times were kept) is listed after
  the dated ones under "Time not recorded". Needs test cases too;
- ``both``: the graph, then the timeline.

Disclosure: only findings the report holds are named. A finding the
report leaves out is taken out of the path and its neighbours joined, so a
test case that led to it shows no trace of it; the fix set is worked out
over the whole chain all the same, and when it holds such a finding the
caption says only that fixes outside the report are part of it.

The interactive HTML report prints its own full graph, never the
timeline (``formats_for``): pre-flight says so for a timeline.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from utils.reports.blocks.base import HTML, PDF, CommonOptions

kind = 'attack_narrative'
label = 'Attack narrative'
description = ('How the attack unfolded: the attack path (or the whole attack graph), a timeline of the steps '
               'with their techniques, whether each was detected and the findings it led to, or both.')
needs = ('chain', 'findings', 'testcases')
formats = (PDF, HTML)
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
    view: Literal['path', 'everything'] = Field(
        'path', description='Graph: the attack path only (where it started, each step with its time and '
                            'whether it was detected, the findings it led to, the objective), or everything '
                            '(every finding, test case and asset).')
    unlinked_findings: Literal['group', 'show', 'hide'] = Field(
        'group', description='Everything graph only: findings linked only to their assets (no test case led to '
                             'them and they are not in the attack chain). Group them into one box per asset, '
                             'show each one, or leave them out. A printed graph fits at most 12 boxes in a '
                             'column.')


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


# ── the attack path view ────────────────────────────────────────────────────

MAX_FIGURES = 6            # attack paths drawn; the largest, in the order they happened
# Content area of a landscape page (20 mm side margins, 26 / 24 mm top and
# bottom), and the height a figure may take on it (the block's heading, the
# caption and a mark strip share the page). Portrait: the figure alone.
LANDSCAPE_WIDTH_PT = {'letter': 792.0 - 113.39, 'a4': 841.89 - 113.39}
LANDSCAPE_FIG_H_PT = {'letter': 612.0 - 141.73 - 100, 'a4': 595.28 - 141.73 - 100}
PORTRAIT_FIG_H_PT = {'letter': 792.0 - 141.73 - 120, 'a4': 841.89 - 141.73 - 120}


def _norm(node) -> tuple:
    return (str(node[0]), str(node[1]))


def _join_hidden(edges: list, shown: set) -> list:
    """The edges between shown nodes, a route through nodes not shown
    (findings the report leaves out) joined into one edge, so nothing about
    those is drawn."""
    succ: dict = {}
    for s, t in edges:
        succ.setdefault(s, set()).add(t)
    out = []
    for s in sorted(succ):
        if s not in shown:
            continue
        seen, stack, reached = {s}, sorted(succ[s]), set()
        while stack:
            m = stack.pop()
            if m in seen:
                continue
            seen.add(m)
            if m in shown:
                reached.add(m)
            else:
                stack.extend(sorted(succ.get(m, ())))
        out.extend((s, t) for t in sorted(reached))
    return out


def _parts(edges: list) -> list[list]:
    """Weakly connected parts of the graph, each its nodes sorted."""
    adj: dict = {}
    for s, t in edges:
        adj.setdefault(s, set()).add(t)
        adj.setdefault(t, set()).add(s)
    seen: set = set()
    parts = []
    for start in sorted(adj):
        if start in seen:
            continue
        part, stack = set(), [start]
        while stack:
            n = stack.pop()
            if n in part:
                continue
            part.add(n)
            stack.extend(adj[n])
        seen |= part
        parts.append(sorted(part))
    return parts


def path_components(chain_edges, entries=(), shown=frozenset(), discovered=None) -> list[dict]:
    """The attack paths (module docstring) as plain graphs over ``(type,
    id)`` nodes: ``[{nodes, edges: [(s, t, kind)], starts, objectives, side,
    fallback}]``, one per weakly connected part.

    ``chain_edges``: the chain links, ``(source, target)``; ``entries``:
    nodes an attacker node points at; ``shown``: the nodes the report may
    print (the findings it holds, its test cases, vault items);
    ``discovered``: test case → the findings it led to (shown ones). With
    no chain link between shown nodes, the test case → finding links are
    the paths (``fallback``)."""
    from utils.reports.attack_paths import endpoints
    discovered = {k: list(v) for k, v in (discovered or {}).items()}
    edges = []
    for s, t in chain_edges or ():
        s, t = _norm(s), _norm(t)
        if s != t and (s, t) not in edges:
            edges.append((s, t))
    joined = _join_hidden(edges, set(shown))
    fallback = not joined
    if fallback:
        joined = [(t, f) for t in sorted(discovered) for f in discovered[t] if t != f]
        entries = ()
    if not joined:
        return []
    starts, objectives = endpoints(joined, [e for e in (entries or ()) if e in shown])
    starts, objectives = set(starts), set(objectives)
    out = []
    for part in _parts(joined):
        inside = set(part)
        nodes = list(part)
        p_edges = [(s, t, 'chain') for s, t in joined if s in inside]
        side: list = []
        if not fallback:
            for t in part:
                if t[0] != 'testcase':
                    continue
                for f in discovered.get(t, ()):
                    if f in inside:
                        continue
                    if f not in side:
                        side.append(f)
                    p_edges.append((t, f, 'discovered'))
        out.append({'nodes': nodes + side, 'edges': p_edges, 'side': set(side), 'fallback': fallback,
                    'starts': starts & inside, 'objectives': objectives & inside})
    return out


def _minutes(d) -> Optional[int]:
    from datetime import datetime
    if not isinstance(d, datetime):
        return None
    return int((d.replace(tzinfo=None) - datetime(1970, 1, 1)).total_seconds() // 60)


def prepare_path(doc) -> dict:
    """The attack paths of the document (module docstring) as plain data
    for ``build``: ``{'figures': [...], 'fallback': bool}``. Only findings
    the document holds are in it."""
    from utils.reports import attack_paths as ap
    from utils.reports.blocks import records as R
    f_by_id = {f.id: f for f in doc.findings}
    t_by_id = {t.id: t for t in doc.testcases}
    f_by_ref = {f.ref: f for f in doc.findings}
    data = (doc.extras or {}).get('attack_paths') or {}
    if data.get('edges'):
        chain = [(tuple(e['s']), tuple(e['t'])) for e in data['edges']]
    else:
        chain = [((e.get('source_type'), e.get('source_id')), (e.get('target_type'), e.get('target_id')))
                 for e in (doc.extras or {}).get('chain') or []]
    chain = [(_norm(s), _norm(t)) for s, t in chain if s[1] and t[1]]
    entries = [_norm(e) for e in data.get('entries') or []]
    shown = ({('finding', i) for i in f_by_id} | {('testcase', i) for i in t_by_id}
             | {n for e in chain for n in e if n[0] == 'vault_item'})
    discovered: dict = {}
    for t in doc.testcases:
        fs = [('finding', f_by_ref[lf.ref].id) for lf in t.findings if lf.ref in f_by_ref]
        if fs:
            discovered[('testcase', t.id)] = fs
    comps = path_components(chain, entries, shown, discovered)
    if not comps:
        return {'figures': [], 'fallback': False, 'chain': bool(chain), 'testcases': bool(t_by_id)}
    fallback = comps[0]['fallback']

    # The fewest fixes that break the paths (the fixes block's answer), over
    # the whole chain: findings the report leaves out included, never named.
    # With no chain there is no answer to show (the fixes block has none).
    refs = {fid: f.ref for fid, f in f_by_id.items()}
    cut: set = set()
    if not fallback:
        res = ap.min_fix_set(chain, entries, data.get('findings') or {}, in_document=set(f_by_id), refs=refs)
        cut = set(res.cut)
    hidden_cut = [n for n in cut if n not in shown]
    # Which part of the drawing a fix outside the report belongs to.
    whole_parts = _parts(chain)

    def hidden_fix(nodes: set) -> bool:
        return any(h in p and nodes & set(p) for h in hidden_cut for p in whole_parts)

    figures = []
    vault_no = 0
    for c in comps:
        nodes = []
        for n in c['nodes']:
            typ, nid = n
            role = 'start' if n in c['starts'] else 'objective' if n in c['objectives'] else ''
            if typ == 'finding':
                f = f_by_id[nid]
                nodes.append({'id': f.ref, 'type': 'finding', 'ref': f.ref, 'title': f.title, 'sev': f.severity,
                              'assets': [a.name for a in f.assets], 'role': role, 'hl': n in cut,
                              'side': n in c['side'], **R.mark_data(f.mark)})
            elif typ == 'testcase':
                t = t_by_id[nid]
                done = _has_result(t)
                when = t.executed_at if done else None
                assessed = done and t.detection_outcome in ('detected', 'partial', 'missed')
                nodes.append({'id': t.ref, 'type': 'testcase', 'ref': t.ref, 'title': t.title,
                              'assets': list(t.assets), 'role': role, 'hl': False, 'side': False,
                              'ts': _minutes(when), 'day': f'{when:%b} {when.day}' if when else '',
                              'hm': R.time_text(when), 'executed': done,
                              'detection': t.detection if assessed else '',
                              'outcome': t.detection_outcome if assessed else 'not_assessed',
                              **R.mark_data(t.mark)})
            else:
                vault_no += 1
                nodes.append({'id': f'cred-{vault_no}', 'type': 'vault_item', 'ref': '', 'title': 'Credential',
                              'assets': [], 'role': role, 'hl': False, 'side': False,
                              'mark': '', 'mark_color': '', 'mark_level': ''})
        ids = {n: d['id'] for n, d in zip(c['nodes'], nodes)}
        figures.append({'nodes': nodes, 'edges': [{'s': ids[s], 't': ids[t], 'kind': k} for s, t, k in c['edges']],
                        'hidden_fix': hidden_fix(set(c['nodes']))})
    return {'figures': figures, 'fallback': fallback, 'chain': bool(chain), 'testcases': bool(t_by_id)}


def prepare(doc, spec) -> dict:
    opts = spec.options or {}
    mode = opts.get('mode', 'graph')
    out: dict = {}
    if mode in ('graph', 'both') and opts.get('view', 'path') == 'path':
        out['path'] = prepare_path(doc)
    if mode != 'graph':
        out['timeline'] = timeline(doc, opts)
    return out


# ── captions ────────────────────────────────────────────────────────────────

def _plural(n: int, one: str, many: str) -> str:
    return f'{n} {one if n == 1 else many}'


def join_and(items: list) -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + ' and ' + items[-1]


def elapsed_text(minutes: int) -> str:
    """"45 minutes", "4 hours", "3 days" (rounded)."""
    if minutes < 60:
        return _plural(minutes, 'minute', 'minutes')
    if minutes < 48 * 60:
        return _plural(round(minutes / 60), 'hour', 'hours')
    return _plural(round(minutes / 1440), 'day', 'days')


def _name(n: dict) -> str:
    return 'a credential' if n.get('type') == 'vault_item' or not n.get('title') else f'“{n["title"]}”'


def caption(nodes: list, hidden_fix: bool = False) -> str:
    """The figure's caption, from its data only: where it started and
    ended, how long it took (first to last dated step), how many steps were
    detected, and the fixes that break it."""
    starts = [n for n in nodes if n.get('role') == 'start']
    ends = [n for n in nodes if n.get('role') == 'objective']
    s_txt = _name(starts[0]) if len(starts) == 1 else _plural(len(starts), 'starting point', 'starting points')
    e_txt = _name(ends[0]) if len(ends) == 1 else _plural(len(ends), 'objective', 'objectives')
    parts = []
    if starts and ends:
        ts = sorted(n['ts'] for n in nodes if n.get('ts') is not None)
        span = ts[-1] - ts[0] if len(ts) > 1 else 0
        parts.append(f'From {s_txt} to {e_txt}' + (f' in {elapsed_text(span)}' if span > 0 else '') + '.')
    steps = [n for n in nodes if n.get('type') == 'testcase' and n.get('executed')]
    rated = [n for n in steps if n.get('outcome') in ('detected', 'partial', 'missed')]
    missed = sum(1 for n in rated if n['outcome'] == 'missed')
    partial = sum(1 for n in rated if n['outcome'] == 'partial')
    what = 'steps' if len(rated) == len(steps) else 'assessed steps'
    if len(rated) == 1:
        one = 'The step' if len(steps) == 1 else 'The one assessed step'
        parts.append(f"{one} was {'not detected' if missed else 'only partly detected' if partial else 'detected'}.")
    elif rated and missed:
        parts.append(f"{missed} of {len(rated)} {what} {'was' if missed == 1 else 'were'} not detected"
                     + (f', {partial} only partly' if partial else '') + '.')
    elif rated:
        parts.append(f'All {len(rated)} {what} were detected' + (f', {partial} only partly' if partial else '') + '.')
    fixes = [n['ref'] for n in nodes if n.get('hl') and n.get('ref')]
    if fixes and hidden_fix:
        parts.append(f'Fixing {join_and(fixes)}, together with fixes outside the scope of this report, '
                     f'breaks this path.')
    elif fixes:
        parts.append(f'Fixing {join_and(fixes)} breaks this path.')
    elif hidden_fix:
        parts.append('The fixes that break this path are outside the scope of this report.')
    return ' '.join(parts)


def alt_text(nodes: list, edges: list, number: str = '') -> str:
    """The figure's text alternative: the path column by column."""
    from utils.reports import svg as _svgmod
    layer = _svgmod.layer_nodes(nodes, edges)
    cols: dict = {}
    for n in nodes:
        cols.setdefault(layer[n['id']], []).append(n)

    def one(n: dict) -> str:
        bits = [p for p in (n.get('ref'), n.get('title')) if p]
        extra = [p for p in (n.get('time'), (n.get('detection') or '').lower()) if p]
        role = {'start': 'start: ', 'objective': 'objective: '}.get(n.get('role') or '', '')
        return role + ' '.join(bits) + (f" ({', '.join(extra)})" if extra else '')
    steps = '; then '.join(' and '.join(one(n) for n in cols[c]) for c in sorted(cols))
    return f'Attack path{(" " + number) if number else ""}: {steps}.'


# ── fitting a path onto pages ───────────────────────────────────────────────

def _subpath(fig: dict, objective: str) -> dict:
    """The part of a path that leads to one objective (its ancestors along
    chain links, and the findings off the chain its steps led to)."""
    preds: dict = {}
    for e in fig['edges']:
        if e['kind'] == 'chain':
            preds.setdefault(e['t'], set()).add(e['s'])
    keep, stack = set(), [objective]
    while stack:
        n = stack.pop()
        if n in keep:
            continue
        keep.add(n)
        stack.extend(preds.get(n, ()))
    for e in fig['edges']:
        if e['kind'] == 'discovered' and e['s'] in keep:
            keep.add(e['t'])
    nodes = [dict(n, role='' if n.get('role') == 'objective' and n['id'] != objective else n.get('role'))
             for n in fig['nodes'] if n['id'] in keep]
    return {**fig, 'nodes': nodes, 'edges': [e for e in fig['edges'] if e['s'] in keep and e['t'] in keep]}


def _folded(fig: dict) -> dict:
    """The path with the findings off the chain folded into the box of the
    step that led to them ("Led to F03, F04")."""
    side = {n['id'] for n in fig['nodes'] if n.get('side')}
    if not side:
        return fig
    led: dict = {}
    for e in fig['edges']:
        if e['t'] in side:
            led.setdefault(e['s'], []).append(e['t'])
    nodes = [dict(n, led=led.get(n['id'], [])) for n in fig['nodes'] if n['id'] not in side]
    return {**fig, 'nodes': nodes, 'edges': [e for e in fig['edges'] if e['t'] not in side], 'folded': True}


def fit_path(fig: dict, *, page_size: str, tokens=None, title: str = 'Attack path'):
    """(svg, landscape) for one path, or None when no page holds it: on a
    portrait page when it fits three columns, else on a landscape page
    (wrapped onto further rows when wider), else wrapped on a portrait
    page."""
    from utils.reports import svg as _svgmod
    from utils.reports.paged.view import CONTENT_WIDTH_PT
    size = page_size if page_size in LANDSCAPE_WIDTH_PT else 'letter'
    portrait = (CONTENT_WIDTH_PT[size], PORTRAIT_FIG_H_PT[size], False)
    landscape = (LANDSCAPE_WIDTH_PT[size], LANDSCAPE_FIG_H_PT[size], True)
    cols = _svgmod.path_columns(fig['nodes'], fig['edges'])
    tries = ([portrait] if cols <= _svgmod.per_band(portrait[0]) else []) + [landscape, portrait]
    for width, height, land in tries:
        drawn = _svgmod.path_figure(fig['nodes'], fig['edges'], tokens=tokens, width=width, max_height=height,
                                    title=title)
        if drawn:
            return drawn[0], land
    return None


def _time_labels(nodes: list) -> None:
    days = {n['day'] for n in nodes if n.get('day')}
    for n in nodes:
        if n.get('hm'):
            n['time'] = f"{n['day']}, {n['hm']}" if len(days) > 1 else n['hm']


def _cross_ref(v, others: list) -> Optional[dict]:
    """Where the findings not on a path are listed: the first findings
    summary (else finding details) block whose filters admit them all."""
    from utils.reports.blocks.filters import admits
    for kind_ in ('findings_summary', 'finding_details'):
        for blk in v.paged.get('blocks') or []:
            if blk.get('kind') != kind_ or not blk.get('title'):
                continue
            opts = blk.get('options') or {}
            if opts.get('show_title') is False:
                continue
            if all(admits(opts, f['severity'], f['status_group']) for f in others):
                return {'href': f"#{blk['id']}", 'title': blk['title']}
    return None


def build_path(v, b, data: dict) -> dict:
    """The figures, captions and the line under them, for ``build``."""
    from utils.reports.paged.view import _svg
    ctx_refs = {f['ref']: f for f in v.ctx['findings']}
    figs = []
    for fig in data.get('figures') or []:
        # Never a finding the printed document does not hold (a preview's
        # subset prints the same findings; this is the guard).
        nodes = [n for n in fig['nodes'] if n['type'] != 'finding' or n['ref'] in ctx_refs]
        keep = {n['id'] for n in nodes}
        figs.append({**fig, 'nodes': nodes, 'edges': [e for e in fig['edges'] if e['s'] in keep and e['t'] in keep]})
    figs = [f for f in figs if len(f['nodes']) >= 2 and f['edges']]

    placed: list = []
    dropped = 0
    for fig in figs:
        objectives = [n['id'] for n in fig['nodes'] if n.get('role') == 'objective']
        queue = [fig]
        for attempt in ('whole', 'split', 'fold'):
            nxt, failed = [], []
            for f in queue:
                _time_labels(f['nodes'])
                drawn = fit_path(f, page_size=v.page_size, tokens=v.tokens)
                (nxt if drawn else failed).append((f, drawn))
            placed.extend(x for x in nxt)
            if not failed:
                break
            if attempt == 'whole':
                queue = ([_subpath(f, o) for f, _d in failed for o in objectives] if len(objectives) > 1
                         else [f for f, _d in failed])
            elif attempt == 'split':
                queue = [_folded(f) for f, _d in failed]
            else:
                dropped += len(failed)
    # The largest paths, in the order they happened.
    placed.sort(key=lambda p: -len(p[0]['nodes']))
    more = max(0, len(placed) - MAX_FIGURES) + dropped
    placed = placed[:MAX_FIGURES]
    placed.sort(key=lambda p: (min((n['ts'] for n in p[0]['nodes'] if n.get('ts') is not None), default=1 << 62),
                               p[0]['nodes'][0]['id']))
    out = []
    for i, (fig, _drawn) in enumerate(placed, 1):
        number = f'{i} of {len(placed)}' if len(placed) > 1 else ''
        alt = alt_text(fig['nodes'], fig['edges'], number)
        svg_text, land = fit_path(fig, page_size=v.page_size, tokens=v.tokens, title=alt)
        no = v.figures.next()
        tmark, top, bottom = v.table_mark(fig['nodes'])
        cap = caption(fig['nodes'], fig.get('hidden_fix', False))
        out.append({'svg': _svg(svg_text), 'landscape': land, 'number': no, 'mark': tmark,
                    'label': f'Attack path {number}.' if number else '', 'caption': cap,
                    'above': top, 'below': bottom})
    if more:
        v.notes.append(f'{_plural(more, "attack path was", "attack paths were")} left out of the attack '
                       f'narrative: at most {MAX_FIGURES} are drawn, and a path too large for a page is not.')
    drawn_refs = {n['ref'] for fig, _d in placed for n in fig['nodes'] if n['type'] == 'finding'}
    others = [f for f in v.ctx['findings'] if f['ref'] not in drawn_refs]
    line = ''
    if more:
        line = f"{_plural(more, 'more attack path is', 'more attack paths are')} not drawn. "
    if others:
        what = 'other findings' if out else 'findings'
        what1 = 'other finding' if out else 'finding'
        where = 'an attack path' if not more else 'the attack paths drawn here'
        line += (f"{len(others)} {what1 if len(others) == 1 else what} {'is' if len(others) == 1 else 'are'} "
                 f"not part of {where}.")
    link = _cross_ref(v, others) if others else None
    intro = ('No attack chain was recorded: each path below is a test case and the findings it led to.'
             if out and data.get('fallback') else '')
    if out:
        why = ''
    elif figs:
        why = 'The attack paths are too large to draw on a page.'
    elif data.get('chain') and not data.get('testcases'):
        why = ('No attack path to draw: the attack chain runs through test cases, and this report does not '
               'include test cases.')
    else:
        why = 'No attack path was recorded: no attack chain, and no test case is linked to a finding.'
    return {'figures': out, 'others': line.strip() if out else '', 'others_link': link if out else None,
            'recorded': bool(figs), 'intro': intro, 'why': why}


def build(v, b):
    from utils.reports import svg as _svgmod
    from utils.reports.paged.view import _TC_STATUS_CLASS, _svg
    opts = b.get('options') or {}
    mode = opts.get('mode', 'graph')
    view = opts.get('view', 'path')
    graph = None
    too_big = None
    path = {'figures': [], 'others': '', 'others_link': None, 'recorded': False, 'intro': '', 'why': ''}
    if mode in ('graph', 'both') and view == 'path' and v.show_graph:
        path = build_path(v, b, (b.get('data') or {}).get('path') or {})
    elif mode in ('graph', 'both') and view == 'everything' and v.ctx['findings'] and v.show_graph:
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
    figures = path['figures']
    tl = (b.get('data') or {}).get('timeline') if mode in ('timeline', 'both') else None
    preview_note = too_big if v.limit else None     # a block preview (the builder)
    if mode == 'graph' and view == 'path' and v.show_graph and not figures and v.limit:
        # A block preview (the builder): why the report leaves the block out.
        preview_note = ('Nothing to draw, so the report leaves this block out: ' + path['why'] + ' '
                        + (path['others'] + ' ' if path['others'] else '')
                        + 'The "Everything" graph draws every finding.').strip()
    if mode == 'graph' and not graph and not figures and not preview_note:
        return None
    if mode != 'graph' and not graph and not figures and not (tl and tl['steps']) and opts.get('hide_when_empty'):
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
    no_path = ''
    if mode == 'both' and view == 'path' and v.show_graph and not figures:
        no_path = path['why']
    return v.frame(b, template, mode=mode, svg=graph, preview_note=preview_note,
                   figures=figures, lead_landscape=bool(figures and figures[0]['landscape']),
                   others=path['others'], others_link=path['others_link'], no_path=no_path,
                   intro=path['intro'],
                   timeline=tl is not None, rows=rows, summary=summary,
                   table_mark=tmark, above=top, below=bottom,
                   show_techniques=bool(opts.get('show_techniques', True)),
                   show_detection=bool(opts.get('show_detection', True)),
                   show_findings=bool(opts.get('show_findings', True)))
