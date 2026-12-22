"""Which findings to fix to break every attack path (review §7.1: "3 fixes
break every path we used").

The attack paths are the engagement's attack chain: the operators' chain
links (``ChainLink``, "source led to target") between test cases, findings
and vault items. Where they start and end:

- **starting points**: the chain nodes an attacker node points at (the
  attack graph's "attacks" edges into a test case or finding). A part of
  the chain no attacker node points into starts at its nodes with no
  incoming link;
- **objectives**: chain nodes with no outgoing link (where the chain
  stops). Chain links have no objective flag, so the end of the chain is
  what was reached.

A path is a route along chain links from a starting point to an objective.
Fixing a finding breaks every path through it. The smallest set of
findings whose fix breaks every path that runs through at least one
finding is a minimum vertex cut, found exactly with max-flow
(Edmonds–Karp) on a graph where each finding is split into an in and an
out node joined by capacity 1, everything else is uncuttable, and each
node is doubled by whether the path has passed a finding yet (so a path
that runs through no finding cannot make the cut infinite: it is reported
apart, as "breaks no fix"). Findings whose status reports leave out
(Withdrawn) are not real weaknesses: they pass paths through and are never
in the set.

Ties (several smallest sets): capacities ``M + 2**rank`` make the size
count first and then prefer, lexicographically, avoiding the least
preferred finding: findings ranked by higher severity, then fewer affected
assets, then one the report holds, then the reference / id, so the answer
is the same every time.

Paths are listed for reading only (each fix with the paths it breaks):
simple paths, enumerated up to ``MAX_PATHS``. The cut itself is computed
on the whole graph and is exact however many paths there are (on a chain
with a cycle a "path" may revisit a node; operator chains are acyclic in
practice).

Pure functions over plain data: no database, no ORM (unit-tested on small
graphs with known answers).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Iterable, Optional

_SEV_RANK = {'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3, 'INFO': 4}
MAX_PATHS = 200
# Steps the path listing may take on a large, tangled chain (the cut does not
# depend on it).
MAX_WORK = 50_000

Node = tuple  # (type, id): ('finding', '<uuid>'), ('testcase', ...), ('vault_item', ...)


@dataclass
class CutResult:
    cut: list                    # findings to fix (Node), most preferred first
    sources: list                # starting points (Node), sorted
    targets: list                # objectives (Node), sorted
    paths: list                  # simple paths through a fixable finding (lists of Node), up to MAX_PATHS
    unbreakable: list            # simple paths through no fixable finding, up to MAX_PATHS
    truncated: bool = False      # more paths than were listed
    breaks: dict = field(default_factory=dict)   # cut node → indexes into paths

    @property
    def empty(self) -> bool:
        return not self.paths and not self.unbreakable


class _Flow:
    """Edmonds–Karp max-flow over integer capacities (Python ints: exact)."""

    def __init__(self):
        self.cap: list[dict] = []

    def node(self) -> int:
        self.cap.append({})
        return len(self.cap) - 1

    def edge(self, u: int, v: int, c: int) -> None:
        self.cap[u][v] = self.cap[u].get(v, 0) + c
        self.cap[v].setdefault(u, 0)

    def max_flow(self, s: int, t: int) -> int:
        total = 0
        while True:
            prev = {s: None}
            q = deque([s])
            while q and t not in prev:
                u = q.popleft()
                for v in sorted(self.cap[u]):          # sorted: deterministic
                    if v not in prev and self.cap[u][v] > 0:
                        prev[v] = u
                        q.append(v)
            if t not in prev:
                return total
            push, v = None, t
            while prev[v] is not None:
                u = prev[v]
                push = self.cap[u][v] if push is None else min(push, self.cap[u][v])
                v = u
            v = t
            while prev[v] is not None:
                u = prev[v]
                self.cap[u][v] -= push
                self.cap[v][u] += push
                v = u
            total += push

    def reachable(self, s: int) -> set:
        seen, q = {s}, deque([s])
        while q:
            u = q.popleft()
            for v, c in self.cap[u].items():
                if c > 0 and v not in seen:
                    seen.add(v)
                    q.append(v)
        return seen


def _norm(node) -> Node:
    return (str(node[0]), str(node[1]))


def endpoints(edges: Iterable, entries: Iterable = ()) -> tuple[list, list]:
    """(starting points, objectives) of the chain (module docstring)."""
    out_deg: dict = {}
    in_deg: dict = {}
    adj: dict = {}
    for s, t in edges:
        out_deg[s] = out_deg.get(s, 0) + 1
        in_deg[t] = in_deg.get(t, 0) + 1
        out_deg.setdefault(t, 0)
        in_deg.setdefault(s, 0)
        adj.setdefault(s, set()).add(t)
        adj.setdefault(t, set()).add(s)
    nodes = set(out_deg)
    entry_set = {e for e in entries if e in nodes}
    # Weakly connected parts: one with an attacker node pointing into it
    # starts there; the others at their nodes with no incoming link.
    sources = set(entry_set)
    seen: set = set()
    for start in sorted(nodes):
        if start in seen:
            continue
        part, stack = set(), [start]
        while stack:
            n = stack.pop()
            if n in part:
                continue
            part.add(n)
            stack.extend(adj.get(n, ()))
        seen |= part
        if not (part & entry_set):
            sources |= {n for n in part if in_deg.get(n, 0) == 0}
    targets = {n for n in nodes if out_deg.get(n, 0) == 0}
    return sorted(sources), sorted(targets)


def _simple_paths(succ: dict, sources: list, targets: set, limit: int) -> tuple[list, bool]:
    """Simple paths source → objective, depth-first in sorted order, at most
    ``limit`` (and whether there were more)."""
    out: list = []
    work = 0
    for s in sources:
        stack = [(s, [s])]
        while stack:
            work += 1
            if work > MAX_WORK:
                return out, True
            node, path = stack.pop()
            if node in targets:
                if len(out) >= limit:
                    return out, True
                out.append(path)
                continue
            for nxt in sorted(succ.get(node, ()), reverse=True):
                if nxt not in path:
                    stack.append((nxt, path + [nxt]))
    return out, False


def preference_key(node: Node, meta: dict, in_document: set, refs: dict) -> tuple:
    """Most preferred fix first: higher severity, fewer affected assets, one
    the report holds, then its reference, then its id."""
    m = meta.get(node[1]) or {}
    return (_SEV_RANK.get(str(m.get('severity') or 'INFO').upper(), 4), int(m.get('assets') or 0),
            node[1] not in in_document, refs.get(node[1]) or '~', node[1])


def min_fix_set(edges: Iterable, entries: Iterable = (), findings: Optional[dict] = None,
                in_document: Iterable = (), refs: Optional[dict] = None,
                max_paths: int = MAX_PATHS) -> CutResult:
    """The smallest set of findings whose fix breaks every attack path
    through a finding (module docstring).

    ``edges``: (source node, target node) pairs; ``entries``: nodes an
    attacker node points at; ``findings``: finding id → ``{severity,
    assets, excluded}``; ``in_document`` / ``refs``: the findings the report
    holds and their references, for tie-breaking only."""
    findings = findings or {}
    refs = refs or {}
    in_doc = set(in_document or ())
    seen_edges = []
    for s, t in edges:
        s, t = _norm(s), _norm(t)
        if s != t and (s, t) not in seen_edges:
            seen_edges.append((s, t))
    edges = seen_edges
    entries = [_norm(e) for e in entries or ()]
    sources, targets = endpoints(edges, entries)
    if not edges:
        return CutResult([], [], [], [], [])
    succ: dict = {}
    for s, t in edges:
        succ.setdefault(s, set()).add(t)
    nodes = sorted(set(succ) | {t for _s, t in edges})

    def fixable(n: Node) -> bool:
        return n[0] == 'finding' and not (findings.get(n[1]) or {}).get('excluded')

    cuttable = sorted((n for n in nodes if fixable(n)), key=lambda n: preference_key(n, findings, in_doc, refs))
    rank = {n: i for i, n in enumerate(cuttable)}
    big = 2 ** (len(cuttable) + 1)
    inf = big * (len(cuttable) + 2)

    g = _Flow()
    src, sink = g.node(), g.node()
    # (node, passed a fixable finding yet) → (in, out). A fixable finding
    # always has passed = True and one copy; its in → out edge is the cut.
    ports: dict = {}
    for n in nodes:
        for b in ((True,) if fixable(n) else (False, True)):
            i = g.node()
            o = g.node() if fixable(n) else i
            if fixable(n):
                g.edge(i, o, big + 2 ** rank[n])
            ports[(n, b)] = (i, o)
    for s, t in edges:
        for b in (False, True):
            if (s, b) not in ports:
                continue
            nb = True if fixable(t) else b
            g.edge(ports[(s, b)][1], ports[(t, nb)][0], inf)
    for s in sources:
        g.edge(src, ports[(s, fixable(s))][0], inf)
    for t in targets:
        g.edge(ports[(t, True)][1], sink, inf)
    g.max_flow(src, sink)
    side = g.reachable(src)
    cut = [n for n in cuttable if ports[(n, True)][0] in side and ports[(n, True)][1] not in side]

    all_paths, truncated = _simple_paths(succ, sources, set(targets), max_paths * 2)
    paths = [p for p in all_paths if any(fixable(n) for n in p)][:max_paths]
    unbreakable = [p for p in all_paths if not any(fixable(n) for n in p)][:max_paths]
    truncated = truncated or len(paths) + len(unbreakable) < len(all_paths)
    breaks = {n: [i for i, p in enumerate(paths) if n in p] for n in cut}
    return CutResult(cut=cut, sources=sources, targets=targets, paths=paths, unbreakable=unbreakable,
                     truncated=truncated, breaks=breaks)
