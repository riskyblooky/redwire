"""Charts and the attack graph as our own inline SVG, for the paged PDF engine.

Built from numbers and labels only. Rules (design section 4.2):

- every text node goes through ``_esc`` (XML escaping, illegal characters
  dropped); no author value reaches an attribute except colours and font
  stacks that passed ``tokens.is_safe_token``, and those are escaped too;
- no ``<image>``, ``<foreignObject>``, ``<script>``, ``<use>``, ``href`` or
  ``style`` attribute, so nothing in here can fetch or run anything;
- output is deterministic: same input, same bytes (no random ids, fixed
  number formatting).

WeasyPrint 70 does not resolve ``var()`` in inline SVG, and document CSS does
not reach SVG children (verified), so colours and fonts are passed in
resolved: ``tokens`` is the ``tokens.css_tokens(theme)`` dict (None → the
default look). User units are points; ``width`` / ``height`` carry ``pt``.

Data comes in the shape of ``word/context.py::serialize_report``.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, Mapping, Optional

from utils.reports import tokens as _tokens

SEVERITY_ORDER = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")

_XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")

# Content width of an A4 page with 20 mm side margins, in points.
CONTENT_WIDTH_PT = 482.0


def _esc(value: Any) -> str:
    s = "" if value is None else (value if isinstance(value, str) else str(value))
    s = _XML_ILLEGAL.sub("", s)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


def _n(x: float) -> str:
    """Fixed, short number formatting (deterministic, no exponent)."""
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _clip(text: Any, limit: int) -> str:
    s = "" if text is None else str(text)
    return s if len(s) <= limit else s[: max(limit - 1, 0)] + "…"


class _Palette:
    """Resolved colours and fonts from a ``css_tokens`` dict."""

    def __init__(self, tokens: Optional[Mapping[str, str]]):
        base = _tokens.derive_tokens({}).tokens
        given = tokens or {}
        self._t = {k: (given[k] if _tokens.is_safe_token(k, given.get(k)) else v) for k, v in base.items()}

    def __getitem__(self, name: str) -> str:
        return self._t[name]

    def sev(self, severity: str) -> str:
        tok = _tokens.SEVERITY_TOKENS.get(str(severity or "").upper(), "rw-info")
        return self._t[tok]

    @property
    def font(self) -> str:
        return self._t["rw-font-body"]


def _svg_open(w: float, h: float, title: str, pal: _Palette, cls: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" class="rw-chart {cls}" role="img" '
        f'width="{_n(w)}pt" height="{_n(h)}pt" viewBox="0 0 {_n(w)} {_n(h)}" '
        f'font-family="{_esc(pal.font)}">',
        f"<title>{_esc(title)}</title>",
    ]


def _text(x: float, y: float, s: Any, *, size: float, fill: str, weight: int = 400,
          anchor: str = "start") -> str:
    a = "" if anchor == "start" else f' text-anchor="{anchor}"'
    w = "" if weight == 400 else f' font-weight="{weight}"'
    return (f'<text x="{_n(x)}" y="{_n(y)}" font-size="{_n(size)}" fill="{fill}"{w}{a}>'
            f"{_esc(s)}</text>")


def _counts(counts: Any) -> dict[str, int]:
    """Severity → count from a mapping or ``counts.severity_rows``."""
    out = {s: 0 for s in SEVERITY_ORDER}
    if isinstance(counts, Mapping):
        items = counts.items()
    else:
        items = ((r.get("severity"), r.get("count")) for r in (counts or []))
    for sev, n in items:
        key = str(sev or "").upper()
        if key in out:
            try:
                out[key] += max(int(n or 0), 0)
            except (TypeError, ValueError):
                continue
    return out


def _label(sev: str) -> str:
    return sev.title()


# ── Severity distribution: one stacked bar (the target sample) ────────

def severity_bar_svg(counts: Any, *, tokens: Optional[Mapping[str, str]] = None,
                     width: float = CONTENT_WIDTH_PT, height: float = 17.0) -> str:
    """A full-width bar split by severity, each segment carrying its count.

    ``counts``: ``{severity: n}`` or ``counts.severity_rows``. With no
    findings it draws an empty bar that says so."""
    pal = _Palette(tokens)
    c = _counts(counts)
    total = sum(c.values())
    summary = ", ".join(f"{_label(s)} {c[s]}" for s in SEVERITY_ORDER)
    out = _svg_open(width, height, f"Findings by severity: {summary}." if total else
                    "Findings by severity: no findings.", pal, "rw-sev-bar")
    if not total:
        out.append(f'<rect x="0" y="0" width="{_n(width)}" height="{_n(height)}" fill="{pal["rw-wash"]}"/>')
        out.append(_text(6, height / 2 + 3, "No findings", size=8, fill=pal["rw-mute"]))
        out.append("</svg>")
        return "\n".join(out)
    gap = 1.4
    present = [s for s in SEVERITY_ORDER if c[s]]
    avail = width - gap * (len(present) - 1)
    x = 0.0
    for i, sev in enumerate(present):
        w = avail * c[sev] / total if i < len(present) - 1 else width - x
        out.append(f'<rect x="{_n(x)}" y="0" width="{_n(w)}" height="{_n(height)}" fill="{pal.sev(sev)}"/>')
        label = str(c[sev])
        if w >= 6 + 5.2 * len(label):     # room for the number
            out.append(_text(x + 5.5, height / 2 + 2.9, label, size=8, fill="#ffffff", weight=600))
        x += w + gap
    out.append("</svg>")
    return "\n".join(out)


# ── Severity donut with the total in the middle ───────────────────────

def _sector(cx: float, cy: float, r_out: float, r_in: float, a0: float, a1: float) -> str:
    """Annular sector path, angles in degrees clockwise from 12 o'clock."""
    def pt(r, a):
        t = math.radians(a)
        return cx + r * math.sin(t), cy - r * math.cos(t)
    large = 1 if (a1 - a0) > 180 else 0
    x0, y0 = pt(r_out, a0)
    x1, y1 = pt(r_out, a1)
    x2, y2 = pt(r_in, a1)
    x3, y3 = pt(r_in, a0)
    return (f"M{_n(x0)} {_n(y0)}A{_n(r_out)} {_n(r_out)} 0 {large} 1 {_n(x1)} {_n(y1)}"
            f"L{_n(x2)} {_n(y2)}A{_n(r_in)} {_n(r_in)} 0 {large} 0 {_n(x3)} {_n(y3)}Z")


def severity_donut_svg(counts: Any, total: Optional[int] = None, *,
                       tokens: Optional[Mapping[str, str]] = None, size: float = 96.0,
                       caption: str = "findings") -> str:
    """Ring chart by severity with the total and a caption in the middle."""
    pal = _Palette(tokens)
    c = _counts(counts)
    s = sum(c.values())
    shown_total = s if total is None else total
    summary = ", ".join(f"{_label(k)} {c[k]}" for k in SEVERITY_ORDER)
    out = _svg_open(size, size, f"{shown_total} {caption}: {summary}.", pal, "rw-sev-donut")
    cx = cy = size / 2.0
    r_out = size / 2.0 - 1.5
    r_in = r_out * 0.62
    if not s:
        for a0, a1 in ((0, 180), (180, 360)):
            out.append(f'<path d="{_sector(cx, cy, r_out, r_in, a0, a1)}" fill="{pal["rw-rule"]}"/>')
    else:
        a = 0.0
        for sev in SEVERITY_ORDER:
            if not c[sev]:
                continue
            ext = 360.0 * c[sev] / s
            # An arc cannot span 360 degrees; split a lone severity in two.
            parts = [(a, a + ext / 2), (a + ext / 2, a + ext)] if ext > 359.9 else [(a, a + ext)]
            for a0, a1 in parts:
                out.append(f'<path d="{_sector(cx, cy, r_out, r_in, a0, a1)}" fill="{pal.sev(sev)}"/>')
            a += ext
        if len([k for k in SEVERITY_ORDER if c[k]]) > 1:   # white separators
            a = 0.0
            for sev in SEVERITY_ORDER:
                if not c[sev]:
                    continue
                t = math.radians(a)
                out.append(f'<line x1="{_n(cx + r_in * math.sin(t))}" y1="{_n(cy - r_in * math.cos(t))}" '
                           f'x2="{_n(cx + (r_out + 1) * math.sin(t))}" y2="{_n(cy - (r_out + 1) * math.cos(t))}" '
                           f'stroke="#ffffff" stroke-width="1.4"/>')
                a += 360.0 * c[sev] / s
    out.append(_text(cx, cy + 4, shown_total, size=size * 0.2, fill=pal["rw-ink"], weight=600, anchor="middle"))
    out.append(_text(cx, cy + 4 + size * 0.11, caption, size=size * 0.075, fill=pal["rw-mute"], anchor="middle"))
    out.append("</svg>")
    return "\n".join(out)


# ── Key figures (the risk overview's strip) ───────────────────────────

def key_figures(ctx: Mapping[str, Any]) -> list[dict]:
    """The risk overview's figures from a serialised report context, as
    today's ``pdf/overview.py`` shows them: overall rating (worst severity,
    with the highest numeric score), findings, assets, test cases, fixed.
    Empty list when the report has no findings (no overview is drawn)."""
    counts = ctx.get("counts") or {}
    if counts.get("count_only"):
        return _count_only_figures(counts)
    findings = list(ctx.get("findings") or [])
    if not findings:
        return []
    rank = {s: i for i, s in enumerate(SEVERITY_ORDER)}
    worst = min((str(f.get("severity") or "INFO").upper() for f in findings),
                key=lambda s: rank.get(s, len(rank)))
    numeric = [f for f in findings
               if (f.get("score") or {}).get("numeric") and (f.get("score") or {}).get("value") is not None]
    if numeric:
        labels = {(f.get("score") or {}).get("label") or "Score" for f in numeric}
        label = labels.pop() if len(labels) == 1 else "Score"
        best = max(float(f["score"]["value"]) for f in numeric)
        rating_note = f"{label} up to {best:.1f}"
    else:
        rating_note = f"{len(findings)} findings rated"
    assets = {a.get("name") for f in findings for a in (f.get("assets") or []) if a.get("name")}
    tcs = (ctx.get("counts") or {}).get("testcases") or {}
    tc_total = tcs.get("total") if isinstance(tcs, Mapping) else None
    if tc_total is None:
        tc_total = len(ctx.get("testcases") or [])
    fixed = sum(1 for f in findings if f.get("status_group") == "remediated")
    return [
        {"key": "rating", "value": _label(worst), "label": "Overall risk", "note": rating_note, "severity": worst},
        {"key": "findings", "value": str(len(findings)), "label": "Findings"},
        {"key": "assets", "value": str(len(assets)), "label": "Assets affected"},
        {"key": "testcases", "value": str(tc_total), "label": "Test cases"},
        {"key": "fixed", "value": str(fixed), "label": "Fixed"},
    ]


def _count_only_figures(counts: Mapping[str, Any]) -> list[dict]:
    """The figures from counts alone (a layout with no findings block:
    numbers of the findings picked, never the findings): no score and no
    assets, which would need the findings themselves."""
    total = int(counts.get("findings") or 0)
    if not total:
        return []
    sev = counts.get("severity") or {}
    worst = next((s for s in SEVERITY_ORDER if sev.get(s)), "INFO")
    tcs = counts.get("testcases") or {}
    fixed = int((counts.get("status_group") or {}).get("remediated") or 0)
    return [
        {"key": "rating", "value": _label(worst), "label": "Overall risk",
         "note": f"{total} finding{'s' if total != 1 else ''} rated", "severity": worst},
        {"key": "findings", "value": str(total), "label": "Findings"},
        {"key": "testcases", "value": str(int(tcs.get("total") or 0)), "label": "Test cases"},
        {"key": "fixed", "value": str(fixed), "label": "Fixed"},
    ]


def key_figures_svg(figures: Iterable[Mapping[str, Any]], *, tokens: Optional[Mapping[str, str]] = None,
                    width: float = CONTENT_WIDTH_PT) -> str:
    """A row of figures, each a rule, a large value and a small label (the
    target sample's ``.facts`` strip). ``figures`` is ``key_figures(ctx)``
    or any list of ``{value, label, note?, severity?}``."""
    pal = _Palette(tokens)
    figs = list(figures)
    height = 56.0
    title = "Key figures: " + "; ".join(
        f"{f.get('label', '')} {f.get('value', '')}" + (f" ({f['note']})" if f.get("note") else "") for f in figs)
    out = _svg_open(width, height, title if figs else "Key figures: none.", pal, "rw-key-figures")
    if not figs:
        out.append("</svg>")
        return "\n".join(out)
    gap = 16.0
    # The rating column ("Critical", "CVSS 3.1 up to 9.8") gets more room.
    weights = [1.5 if f.get("severity") else 1.0 for f in figs]
    unit = (width - gap * (len(figs) - 1)) / sum(weights)
    x = 0.0
    for f, wt in zip(figs, weights):
        col = unit * wt
        colour = pal.sev(f["severity"]) if f.get("severity") else pal["rw-ink"]
        # Clip by an average glyph width (0.6 em large, 0.5 em small).
        out.append(f'<rect x="{_n(x)}" y="0" width="{_n(col)}" height="1.2" fill="{pal["rw-ink"]}"/>')
        out.append(_text(x, 25, _clip(f.get("value"), max(int(col / (19 * 0.6)), 3)), size=19, fill=colour, weight=600))
        small = max(int(col / (8.4 * 0.5)), 4)
        out.append(_text(x, 38, _clip(f.get("label"), small), size=8.4, fill=pal["rw-mute"]))
        if f.get("note"):
            out.append(_text(x, 49, _clip(f["note"], small), size=8.4, fill=pal["rw-mute"]))
        x += col + gap
    out.append("</svg>")
    return "\n".join(out)


# ── Exposure by asset (the risk overview's bottom chart) ──────────────

def asset_exposure(ctx: Mapping[str, Any], limit: int = 6) -> list[tuple[str, dict[str, int], int]]:
    """``(asset name, {severity: count}, total)`` for the most-affected
    assets, most findings first (ties by name), as ``pdf/overview.py``."""
    agg: dict[str, dict[str, int]] = {}
    for f in ctx.get("findings") or []:
        sev = str(f.get("severity") or "INFO").upper()
        for name in _asset_names(f):
            if name:
                d = agg.setdefault(name, {})
                d[sev] = d.get(sev, 0) + 1
    rows = [(name, sevs, sum(sevs.values())) for name, sevs in agg.items()]
    rows.sort(key=lambda r: (-r[2], r[0]))
    return rows[:limit]


def asset_exposure_svg(rows: list, *, tokens: Optional[Mapping[str, str]] = None,
                       width: float = CONTENT_WIDTH_PT, row_h: float = 20.0) -> Optional[str]:
    """Horizontal stacked bars, one per asset, split by severity, with the
    total at the end. ``rows`` is ``asset_exposure(ctx)``; None when empty."""
    if not rows:
        return None
    pal = _Palette(tokens)
    label_w = 150.0
    bar_max = width - label_w - 30.0
    maxt = max(r[2] for r in rows) or 1
    height = len(rows) * row_h + 2
    title = "Exposure by asset: " + "; ".join(f"{name} {total}" for name, _s, total in rows)
    out = _svg_open(width, height, title, pal, "rw-exposure")
    for i, (name, sevs, total) in enumerate(rows):
        y = i * row_h + 4
        out.append(_text(0, y + 8.5, _clip(name, 32), size=8, fill=pal["rw-body"]))
        x = label_w
        for sev in SEVERITY_ORDER:
            c = sevs.get(sev, 0)
            if not c:
                continue
            w = c / maxt * bar_max
            out.append(f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="10" fill="{pal.sev(sev)}" '
                       f'stroke="#ffffff" stroke-width="0.6"/>')
            x += w
        out.append(_text(x + 5, y + 8.5, total, size=8, fill=pal["rw-mute"], weight=600))
    out.append("</svg>")
    return "\n".join(out)


# ── Attack graph ──────────────────────────────────────────────────────
#
# The node and edge model of pdf/attack_graph.py and the interactive
# report: test case → finding (discovered), parent → child test case
# (subtest), finding → asset (impacts), asset | finding → cleanup, plus the
# operator's chain edges. Test cases and findings use their refs as node
# ids; ``chain`` is ``common._resolve_chain_edges(edges, {tc.id: tc.ref},
# {f.id: f.ref}, vault_items)`` (vault nodes, resolved edges, duplicate pairs).

ENTITY_COLOURS = {
    "testcase": "#059669",
    "asset": "#2563eb",
    "cleanup": "#4d7c0f",
    "vault_item": "#ca8a04",
}

EDGE_STYLES = {
    "subtest": ("#94a3b8", 1.0, None),
    "discovered": ("#7c3aed", 1.6, None),
    "impacts": ("#60a5fa", 1.0, "3 3"),
    "cleanup": ("#b45309", 1.0, "2 3"),
    "chain": ("#818cf8", 2.0, None),
}

MAX_GRAPH_ROWS = 12       # the tallest column a static page stays legible with
MIN_GRAPH_NODES = 3

_TC_STATUS = {"pass": "Attack succeeded", "fail": "Attack blocked", "exec": "Executed · no verdict"}


def _tc_node(t: Mapping[str, Any]) -> dict:
    return {"id": t.get("ref") or "", "type": "testcase", "label": t.get("title") or "Test case",
            "did": t.get("ref") or "", "status": _TC_STATUS.get(t.get("status"))}


def _f_node(f: Mapping[str, Any]) -> dict:
    return {"id": f.get("ref") or "", "type": "finding", "label": f.get("title") or "Untitled",
            "did": f.get("ref") or "", "sev": str(f.get("severity") or "INFO").upper()}


def _asset_names(f: Mapping[str, Any]) -> list[str]:
    return [a.get("name") if isinstance(a, Mapping) else a for a in (f.get("assets") or [])]


def _overlay_chain(nodes: list, edges: list, chain) -> list:
    if not chain:
        return edges
    vault_nodes, resolved, dupes = chain
    if not resolved:
        return edges
    have = {n["id"] for n in nodes}
    for v in vault_nodes or []:
        if v["id"] not in have:
            nodes.append({"id": v["id"], "type": "vault_item", "label": v.get("label") or "Vault item", "did": ""})
            have.add(v["id"])
    if dupes:
        edges = [e for e in edges if not (e["kind"] == "discovered" and (e["s"], e["t"]) in dupes)]
    for e in resolved:
        if e["s"] in have and e["t"] in have:
            edges.append({"s": e["s"], "t": e["t"], "kind": "chain"})
    return edges


UNLINKED_MODES = ('group', 'show', 'hide')
GROUP_AT = 3              # more loose findings than this on one asset → one box (the HTML report's rule)
_SEV_RANK = ('CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO')
_SEV_SHORT = {'CRITICAL': 'crit', 'HIGH': 'high', 'MEDIUM': 'med', 'LOW': 'low', 'INFO': 'info'}


def build_attack_graph(ctx: Mapping[str, Any], chain=None, *, unlinked: str = 'show') -> tuple[list[dict], list[dict]]:
    """(nodes, edges) for the whole engagement, as ``_build_full_graph``.

    ``unlinked``: what to do with findings nothing but their assets connects
    (no test case led to them, not in the attack chain, no cleanup hangs off
    them), which otherwise stack up in the first column:

    - ``show``: each its own box (every finding, linked or not);
    - ``group``: more than ``GROUP_AT`` of them on one asset become one
      "N findings" box, as in the interactive HTML report (fewer stay as
      their own boxes; one with no asset at all is not drawn);
    - ``hide``: left out, with any asset only they led to (unless cleanup
      hangs off it).

    Test cases, vault items and cleanup are drawn whatever the option.
    """
    if unlinked not in UNLINKED_MODES:
        unlinked = 'show'
    findings = list(ctx.get("findings") or [])
    testcases = list(ctx.get("testcases") or [])
    nodes = [_tc_node(t) for t in testcases] + [_f_node(f) for f in findings]
    aid: dict[str, str] = {}
    for f in findings:
        for name in _asset_names(f):
            if name and name not in aid:
                aid[name] = f"asset:{len(aid)}"
                nodes.append({"id": aid[name], "type": "asset", "label": name, "did": ""})
    edges: list[dict] = []
    for i, c in enumerate(ctx.get("cleanup") or []):
        cid = f"cleanup:{i}"
        nodes.append({"id": cid, "type": "cleanup", "label": c.get("title") or "Artifact", "did": ""})
        linked_a = next(iter(c.get("assets") or []), None)
        linked_f = next(iter(c.get("finding_refs") or []), None)
        src = aid.get(linked_a) if linked_a in aid else linked_f
        if src:
            edges.append({"s": src, "t": cid, "kind": "cleanup"})
    for t in testcases:
        if t.get("parent_ref"):
            edges.append({"s": t["parent_ref"], "t": t.get("ref") or "", "kind": "subtest"})
        for lf in t.get("findings") or []:
            if lf.get("ref"):
                edges.append({"s": t.get("ref") or "", "t": lf["ref"], "kind": "discovered"})
    drawn = {n["id"] for n in nodes}
    edges = [e for e in edges if e["s"] in drawn and e["t"] in drawn]
    edges = _overlay_chain(nodes, edges, chain)
    impacts = [{"s": f.get("ref") or "", "t": aid[name], "kind": "impacts"}
               for f in findings for name in _asset_names(f) if name in aid]
    if unlinked == 'show':
        return nodes, edges + impacts

    tied = {x for e in edges for x in (e["s"], e["t"])}
    loose = {f.get("ref") or "" for f in findings} - tied
    if unlinked == 'hide':
        # An asset only they led to goes with them (unless cleanup hangs off it).
        edges = edges + [e for e in impacts if e["s"] not in loose]
    else:
        sev = {f.get("ref") or "": str(f.get("severity") or "INFO").upper() for f in findings}
        by_asset: dict[str, list[str]] = {}
        for e in impacts:
            if e["s"] in loose:
                by_asset.setdefault(e["t"], []).append(e["s"])
        grouped: set[tuple[str, str]] = set()
        for asset_id, refs in by_asset.items():
            if len(refs) <= GROUP_AT:
                continue
            counts: dict[str, int] = {}
            for r in refs:
                counts[sev.get(r, "INFO")] = counts.get(sev.get(r, "INFO"), 0) + 1
                grouped.add((r, asset_id))
            top = next((k for k in _SEV_RANK if counts.get(k)), "INFO")
            gid = f"group:{asset_id}"
            nodes.append({"id": gid, "type": "group", "label": f"{len(refs)} findings", "sev": top,
                          "did": " · ".join(f"{counts[k]} {_SEV_SHORT[k]}" for k in _SEV_RANK if counts.get(k))})
            edges.append({"s": gid, "t": asset_id, "kind": "impacts"})
        edges = edges + [e for e in impacts if (e["s"], e["t"]) not in grouped]
    # The option is about findings: only a loose finding (grouped, or left
    # out) and an asset left with no link go. Test cases, vault items and
    # cleanup stay as they are, linked or not.
    linked = {x for e in edges for x in (e["s"], e["t"])}
    drop = {n["id"] for n in nodes
            if n["id"] not in linked and (n["id"] in loose or n["type"] == "asset")}
    return [n for n in nodes if n["id"] not in drop], edges


def build_finding_graph(ctx: Mapping[str, Any], ref: str, chain=None) -> tuple[list[dict], list[dict]]:
    """(nodes, edges) for one finding's attack path, as ``_finding_subgraph``:
    its chain component when it is in one, else the test cases that found it
    (with their parents), the finding, its assets and its cleanup."""
    from utils.reports.common import _chain_component

    findings = {f.get("ref"): f for f in ctx.get("findings") or []}
    testcases = {t.get("ref"): t for t in ctx.get("testcases") or []}
    f = findings.get(ref)
    if f is None:
        return [], []
    if chain and chain[1]:
        vault_nodes, resolved, _ = chain
        comp = _chain_component(ref, resolved)
        if comp:
            vmap = {v["id"]: v for v in vault_nodes or []}
            nodes = []
            for nid in sorted(comp):
                if nid in testcases:
                    nodes.append(_tc_node(testcases[nid]))
                elif nid in findings:
                    nodes.append(_f_node(findings[nid]))
                elif nid in vmap:
                    nodes.append({"id": nid, "type": "vault_item", "label": vmap[nid].get("label") or "Vault item",
                                  "did": ""})
            have = {n["id"] for n in nodes}
            return nodes, [{"s": e["s"], "t": e["t"], "kind": "chain"} for e in resolved
                           if e["s"] in have and e["t"] in have]
    nodes, edges, seen = [], [], set()
    for t in ctx.get("testcases") or []:
        if any(lf.get("ref") == ref for lf in t.get("findings") or []):
            edges.append({"s": t.get("ref"), "t": ref, "kind": "discovered"})
            cur, hops = t, 0
            while cur is not None and hops <= len(testcases):
                hops += 1
                if cur.get("ref") not in seen:
                    seen.add(cur.get("ref"))
                    nodes.append(_tc_node(cur))
                parent = cur.get("parent_ref")
                if parent and parent in testcases:
                    edges.append({"s": parent, "t": cur.get("ref"), "kind": "subtest"})
                    cur = testcases[parent]
                else:
                    cur = None
    nodes.append(_f_node(f))
    names = []
    for name in _asset_names(f):
        if name and name not in names:
            names.append(name)
            nodes.append({"id": f"asset:{name}", "type": "asset", "label": name, "did": ""})
            edges.append({"s": ref, "t": f"asset:{name}", "kind": "impacts"})
    for i, c in enumerate(ctx.get("cleanup") or []):
        if ref in (c.get("finding_refs") or []):
            cid = f"cleanup:{i}"
            nodes.append({"id": cid, "type": "cleanup", "label": c.get("title") or "Artifact", "did": ""})
            linked_a = next(iter(c.get("assets") or []), None)
            src = f"asset:{linked_a}" if linked_a in names else ref
            edges.append({"s": src, "t": cid, "kind": "cleanup"})
    # Dedupe edges (a test case reached twice through a shared parent).
    uniq, keys = [], set()
    for e in edges:
        k = (e["s"], e["t"], e["kind"])
        if k not in keys:
            keys.add(k)
            uniq.append(e)
    return nodes, uniq


def layer_nodes(nodes: list[dict], edges: list[dict]) -> dict[str, int]:
    """Longest-path layering (the web renderGraph topo pass): id → column."""
    ind = {n["id"]: 0 for n in nodes}
    out: dict[str, list] = {n["id"]: [] for n in nodes}
    for e in edges:
        if e["s"] not in out or e["t"] not in ind:
            continue
        out[e["s"]].append(e["t"])
        ind[e["t"]] += 1
    layer = {n["id"]: 0 for n in nodes}
    q = [nid for nid in ind if ind[nid] == 0]
    while q:
        nid = q.pop(0)
        for t in out[nid]:
            if layer[nid] + 1 > layer[t]:
                layer[t] = layer[nid] + 1
            ind[t] -= 1
            if ind[t] == 0:
                q.append(t)
    return layer


def graph_is_drawable(nodes: list[dict], edges: list[dict], *, min_nodes: int = MIN_GRAPH_NODES) -> bool:
    """The full graph's rule: at least three nodes, and no column taller
    than twelve (a static page cannot pan or zoom)."""
    if len(nodes) < min_nodes:
        return False
    return tallest_column(nodes, edges) <= MAX_GRAPH_ROWS


def graph_svg(nodes: list[dict], edges: list[dict], *, tokens: Optional[Mapping[str, str]] = None,
              width: float = CONTENT_WIDTH_PT, compact: bool = False, legend: bool = True,
              title: str = "Attack graph") -> Optional[str]:
    """Draw a layered graph; None when there is nothing to draw."""
    if not nodes:
        return None
    pal = _Palette(tokens)
    nodes = [dict(n) for n in nodes]
    by_id = {n["id"]: n for n in nodes}
    edges = [e for e in edges if e["s"] in by_id and e["t"] in by_id]
    layer = layer_nodes(nodes, edges)
    NW = 118.0 if compact else 138.0
    NH, hgap, vgap = 30.0, 32.0, 12.0
    cols: dict[int, list] = {}
    for n in nodes:
        cols.setdefault(layer[n["id"]], []).append(n)
    max_layer = max(layer.values()) if layer else 0
    max_rows = max(len(v) for v in cols.values())
    w_nat = (max_layer + 1) * NW + max_layer * hgap
    h_nat = max_rows * NH + (max_rows - 1) * vgap
    for L, ns in cols.items():
        col_h = len(ns) * NH + (len(ns) - 1) * vgap
        y0 = (h_nat - col_h) / 2.0
        for i, n in enumerate(ns):
            n["x"] = L * (NW + hgap)
            n["y"] = y0 + i * (NH + vgap)
    pad = 1.0                 # half a node stroke and more, so no edge is clipped
    scale = math.floor(min(1.0, (width - 2 * pad) / w_nat) * 10000) / 10000
    legend_h = 18.0 if legend else 0.0
    out_w = w_nat * scale + 2 * pad
    out_h = h_nat * scale + legend_h + 2 * pad

    counts: dict[str, int] = {}
    for n in nodes:
        counts[n["type"]] = counts.get(n["type"], 0) + 1
    # The chart's text alternative (the PDF's Figure /Alt): what it shows.
    parts = {"testcase": ("test case", "test cases"), "finding": ("finding", "findings"),
             "group": ("group of findings", "groups of findings"),
             "asset": ("asset", "assets"), "cleanup": ("cleanup artefact", "cleanup artefacts"),
             "vault_item": ("vault item", "vault items")}
    summary = ", ".join(f"{counts[k]} {one if counts[k] == 1 else many}"
                        for k, (one, many) in parts.items() if counts.get(k))
    links = f"{len(edges)} link" + ("" if len(edges) == 1 else "s")
    out = _svg_open(width if legend else out_w, out_h,
                    f"{title}: {summary}; {links}.", pal, "rw-attack-graph")
    if legend:
        x = 0.0
        for colour, text in ((ENTITY_COLOURS["testcase"], "Test case"), (pal["rw-info"], "Finding"),
                             (ENTITY_COLOURS["asset"], "Asset"), (ENTITY_COLOURS["cleanup"], "Cleanup")):
            out.append(f'<rect x="{_n(x)}" y="3" width="7" height="7" fill="{colour}"/>')
            out.append(_text(x + 10, 9.5, text, size=8, fill=pal["rw-body"]))
            x += 58
        out.append(_text(x, 9.5, "test → finding: discovered · finding → asset: impacts "
                         "· → cleanup", size=7.3, fill=pal["rw-mute"]))
    out.append(f'<g transform="translate({_n(pad)} {_n(legend_h + pad)}) scale({math.floor(scale * 10000) / 10000:.4f})">')
    for e in edges:
        a, b = by_id[e["s"]], by_id[e["t"]]
        colour, sw, dash = EDGE_STYLES.get(e["kind"], EDGE_STYLES["subtest"])
        sx, sy = a["x"] + NW, a["y"] + NH / 2
        tx, ty = b["x"], b["y"] + NH / 2
        mx = (sx + tx) / 2
        d = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'<path d="M{_n(sx)} {_n(sy)}C{_n(mx)} {_n(sy)} {_n(mx)} {_n(ty)} {_n(tx)} {_n(ty)}" '
                   f'fill="none" stroke="{colour}" stroke-width="{_n(sw)}"{d}/>')
    lim = 20 if compact else 24
    for n in nodes:
        colour = (pal.sev(n.get("sev")) if n["type"] in ("finding", "group")
                  else ENTITY_COLOURS.get(n["type"], ENTITY_COLOURS["cleanup"]))
        x, y = n["x"], n["y"]
        # A highlighted node (a finding to fix, blocks/fix_priorities.py):
        # a heavier outline and "FIX" in its top line.
        hl = bool(n.get("hl"))
        out.append(f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(NW)}" height="{_n(NH)}" rx="4" '
                   f'fill="#ffffff" stroke="{colour}" stroke-width="{"2.6" if hl else "1.1"}"/>')
        out.append(f'<rect x="{_n(x)}" y="{_n(y)}" width="3.2" height="{_n(NH)}" fill="{colour}"/>')
        out.append(f'<circle cx="{_n(x + 12)}" cy="{_n(y + 10)}" r="3" fill="{colour}"/>')
        did = n.get("did") or ""
        top = did
        if n["type"] == "testcase" and n.get("status"):
            top = f"{did} · {n['status']}" if did else n["status"]
        if hl:
            top = f"{top} · FIX" if top else "FIX"
        if top:
            out.append(_text(x + 20, y + 12.5, _clip(top, 30), size=6.3, fill=pal["rw-mute"], weight=600))
        out.append(_text(x + 8, y + NH - 6, _clip(n.get("label"), lim), size=7.4, fill=pal["rw-body"]))
    out.append("</g>")
    out.append("</svg>")
    return "\n".join(out)


def tallest_column(nodes: list[dict], edges: list[dict]) -> int:
    """The most boxes any one column of the drawing holds."""
    layer = layer_nodes(nodes, edges)
    rows: dict[int, int] = {}
    for n in nodes:
        rows[layer[n["id"]]] = rows.get(layer[n["id"]], 0) + 1
    return max(rows.values(), default=0)


def fit_attack_graph(ctx: Mapping[str, Any], chain=None, *, unlinked: str = 'show') -> tuple[list[dict], list[dict]]:
    """``build_attack_graph``, and when that is too tall for a page and the
    option isn't ``show``: without the boxes nothing links (a test case with
    no finding, a vault item off the chain), the picture of connections the
    HTML report draws. A graph that fits is never changed."""
    nodes, edges = build_attack_graph(ctx, chain, unlinked=unlinked)
    if unlinked == 'show' or graph_is_drawable(nodes, edges):
        return nodes, edges
    linked = {x for e in edges for x in (e["s"], e["t"])}
    return [n for n in nodes if n["id"] in linked], edges


def attack_graph_svg(ctx: Mapping[str, Any], *, chain=None, tokens: Optional[Mapping[str, str]] = None,
                     width: float = CONTENT_WIDTH_PT, unlinked: str = 'show') -> Optional[str]:
    """The full-engagement graph, or None when it is too small (under three
    nodes) or too big to read on paper (a column taller than twelve). The
    per-finding paths carry a large engagement.
    ``unlinked``: see ``build_attack_graph``."""
    nodes, edges = fit_attack_graph(ctx, chain, unlinked=unlinked)
    if not graph_is_drawable(nodes, edges):
        return None
    return graph_svg(nodes, edges, tokens=tokens, width=width, compact=False)


def finding_graph_svg(ctx: Mapping[str, Any], ref: str, *, chain=None,
                      tokens: Optional[Mapping[str, str]] = None,
                      width: float = CONTENT_WIDTH_PT) -> Optional[str]:
    """One finding's attack path (compact nodes, no legend); None when the
    finding has nothing linked to it."""
    nodes, edges = build_finding_graph(ctx, ref, chain)
    if len(nodes) < 2:
        return None
    return graph_svg(nodes, edges, tokens=tokens, width=width, compact=True, legend=False,
                     title=f"Attack path for {ref}")


# ── Attack path (the attack narrative's default view, fix priorities) ──
#
# Boxes for the steps of an attack path, never scaled: text is set at its
# printed size (labels at least ``PATH_META_PT``), titles wrap over up to
# ``PATH_TITLE_LINES`` lines measured with the theme's own font metrics, and
# the figure is fitted by layout instead: the caller picks the width (a
# portrait or a landscape page) and a path wider than the page wraps onto
# further rows ("bands"), an edge into the next band routed through the gap
# between them. ``path_figure`` returns None when it cannot be drawn within
# the height given (the caller splits the path or leaves it out).
#
# Nodes (plain dicts): ``id``, ``type`` (testcase | finding | vault_item),
# ``ref`` (T3 / F01), ``title``, ``sev`` (findings), ``assets`` (names),
# ``time`` (printed as is), ``detection`` (the configured result's label) and
# ``outcome`` (detected | partial | missed | not_assessed), ``role`` (start |
# objective | ''), ``hl`` (a finding to fix: "FIX"), ``led`` (refs of findings
# folded into the box: "Led to F03, F04"). Edges: ``s``, ``t``,
# ``kind`` (chain | discovered).

PATH_TITLE_PT = 9.0
PATH_META_PT = 8.5            # the smallest text a path figure prints
PATH_LINE = 11.2
PATH_META_LINE = 11.0
PATH_TITLE_LINES = 3
PATH_MIN_W = 118.0            # narrowest box: ~22 characters a line at 9 pt
PATH_MAX_W = 172.0
PATH_HGAP = 24.0
PATH_VGAP = 12.0
PATH_BAND_GAP = 30.0
PATH_TAG_H = 13.0
PATH_PAD_X = 8.0              # text inset from the box's left (after its colour bar)
PATH_OUTCOME = {"detected": "#16A34A", "partial": None, "missed": "#DC2626"}
PATH_EDGE = {"chain": ("#6366F1", 1.5, None), "discovered": ("#7C3AED", 1.0, "3 2")}

_RW_FAMILY = re.compile(r"'(RW [A-Za-z ]+)'")


def _face_file(stack: str, weight: int) -> Optional[str]:
    """The bundled font file the stack's first family prints ``weight`` in."""
    from utils.reports import font_catalog as _fc
    for name in _RW_FAMILY.findall(stack or ""):
        fam = _fc.FAMILIES.get(name)
        if fam is None:
            continue
        faces = [f for f in fam.faces if f.style == "normal" and f.file.endswith(".ttf")]
        if faces:
            return min(faces, key=lambda f: (abs(f.weight - weight), -f.weight)).file
    return None


_WIDTHS: dict = {}


def _advances(file: Optional[str]) -> Optional[dict]:
    """Code point → advance width in em, from the font file (cached)."""
    if file is None:
        return None
    if file not in _WIDTHS:
        try:
            from fontTools.ttLib import TTFont
            from utils.reports.font_catalog import FONT_DIR
            font = TTFont(str(FONT_DIR / file), lazy=True)
            upem = float(font["head"].unitsPerEm)
            hmtx = font["hmtx"].metrics
            _WIDTHS[file] = {cp: hmtx[g][0] / upem for cp, g in font.getBestCmap().items() if g in hmtx}
            font.close()
        except Exception:      # silent: no fontTools or an unreadable font file; text_width estimates instead
            _WIDTHS[file] = None
    return _WIDTHS[file]


def text_width(text: str, size: float, font: str = "", weight: int = 400) -> float:
    """The printed width of ``text`` in points, from the theme font's own
    metrics (a character the face lacks, or no metrics at all: 0.62 em, a
    wide-ideograph 1 em), with 2 % to spare."""
    adv = _advances(_face_file(font, weight))
    total = 0.0
    for ch in text or "":
        w = adv.get(ord(ch)) if adv else None
        if w is None:
            w = 1.0 if ord(ch) >= 0x2E80 else 0.62
        total += w
    return total * size * 1.02


def ellipsize(text: str, width: float, size: float, font: str = "", weight: int = 400) -> str:
    """``text``, shortened with an ellipsis until it fits ``width``."""
    s = " ".join(str(text or "").split())
    if text_width(s, size, font, weight) <= width:
        return s
    while s and text_width(s.rstrip() + "…", size, font, weight) > width:
        s = s[:-1]
    return (s.rstrip() + "…") if s.strip() else "…"


def wrap_text(text: str, width: float, size: float, font: str = "", weight: int = 400,
              max_lines: int = PATH_TITLE_LINES) -> list[str]:
    """``text`` broken into lines no wider than ``width`` (at word breaks; a
    word too long for a line is split), at most ``max_lines``: the last one
    ends in an ellipsis when the text runs on."""
    def fits(s: str) -> bool:
        return text_width(s, size, font, weight) <= width
    lines: list[str] = []
    cur = ""
    for word in str(text or "").split():
        cand = f"{cur} {word}" if cur else word
        if fits(cand):
            cur = cand
            continue
        if cur:
            lines.append(cur)
            cur = ""
        while not fits(word) and len(word) > 1:
            k = len(word) - 1
            while k > 1 and not fits(word[:k]):
                k -= 1
            lines.append(word[:k])
            word = word[k:]
        cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        rest = " ".join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [ellipsize(rest, width, size, font, weight)]
    return lines or [""]


def order_columns(nodes: list[dict], edges: list[dict], layer: dict, sweeps: int = 2) -> dict[int, list]:
    """Column → its nodes, ordered to cut edge crossings: each column sorted
    by the mean position of its neighbours in the columns before (then
    after), a few sweeps (the barycentre heuristic). Ties keep the order
    before; deterministic."""
    cols: dict[int, list] = {}
    for n in nodes:
        cols.setdefault(layer[n["id"]], []).append(n["id"])
    preds: dict = {n["id"]: [] for n in nodes}
    succs: dict = {n["id"]: [] for n in nodes}
    for e in edges:
        if e["s"] in preds and e["t"] in preds:
            succs[e["s"]].append(e["t"])
            preds[e["t"]].append(e["s"])

    def pos() -> dict:
        out = {}
        for ids in cols.values():
            span = max(len(ids) - 1, 1)
            for i, nid in enumerate(ids):
                out[nid] = i / span if len(ids) > 1 else 0.5
        return out

    order = sorted(cols)
    for _ in range(max(sweeps, 0)):
        for direction, nbrs in ((order[1:], preds), (list(reversed(order[:-1])), succs)):
            for c in direction:
                p = pos()
                ids = cols[c]
                keyed = []
                for i, nid in enumerate(ids):
                    ns = [p[m] for m in nbrs[nid] if m in p]
                    keyed.append((sum(ns) / len(ns) if ns else p[nid], i, nid))
                cols[c] = [nid for _b, _i, nid in sorted(keyed)]
    return cols


def path_columns(nodes: list[dict], edges: list[dict]) -> int:
    """How many columns a path figure of these nodes has."""
    if not nodes:
        return 0
    return max(layer_nodes(nodes, edges).values()) + 1


def per_band(width: float) -> int:
    """How many columns of boxes fit across ``width`` points."""
    return max(1, int((width + PATH_HGAP) // (PATH_MIN_W + PATH_HGAP)))


def _crossings(cols: dict, edges: list[dict]) -> int:
    """Edge crossings between neighbouring columns (for the tests)."""
    idx = {nid: (c, i) for c, ids in cols.items() for i, nid in enumerate(ids)}
    pairs = [(idx[e["s"]], idx[e["t"]]) for e in edges if e["s"] in idx and e["t"] in idx]
    n = 0
    for a in range(len(pairs)):
        for b in range(a + 1, len(pairs)):
            (sa, ta), (sb, tb) = pairs[a], pairs[b]
            if sa[0] == sb[0] and ta[0] == tb[0] and (sa[1] - sb[1]) * (ta[1] - tb[1]) < 0:
                n += 1
    return n


def _node_colour(n: Mapping[str, Any], pal: _Palette) -> str:
    if n.get("type") == "finding":
        return pal.sev(n.get("sev"))
    return ENTITY_COLOURS.get(n.get("type"), ENTITY_COLOURS["vault_item"])


def path_figure(nodes: list[dict], edges: list[dict], *, tokens: Optional[Mapping[str, str]] = None,
                width: float = CONTENT_WIDTH_PT, max_height: Optional[float] = None,
                title: str = "Attack path") -> Optional[tuple[str, float, float]]:
    """(svg, width, height) of an attack path figure no wider than
    ``width`` (wrapped onto further rows when wider) and, when given, no
    taller than ``max_height``; None when there is nothing to draw or it
    would be taller. ``title`` is the figure's text alternative."""
    if not nodes:
        return None
    pal = _Palette(tokens)
    font = pal.font
    nodes = [dict(n) for n in nodes]
    by_id = {n["id"]: n for n in nodes}
    edges = [e for e in edges if e["s"] in by_id and e["t"] in by_id and e["s"] != e["t"]]
    layer = layer_nodes(nodes, edges)
    cols = order_columns(nodes, edges, layer)
    ncols = max(cols) + 1
    bands = -(-ncols // per_band(width))
    per = -(-ncols // bands)                       # balanced: 7 columns → 4 + 3
    pad = PATH_HGAP / 2 + 2 if bands > 1 else 2.0
    box_w = min(PATH_MAX_W, (width - 2 * pad - (per - 1) * PATH_HGAP) / per)
    inner = box_w - PATH_PAD_X - 6

    # Each box's lines, then one height for every box of the figure.
    for n in nodes:
        head = " · ".join(p for p in (n.get("ref"), n.get("time") or (
            str(n.get("sev") or "").title() if n.get("type") == "finding" else "")) if p)
        chip = text_width("FIX", PATH_META_PT, font, 700) + 8 if n.get("hl") else 0
        n["_head"] = ellipsize(head, inner - chip - (4 if chip else 0), PATH_META_PT, font, 600) if head else ""
        n["_chip"] = chip
        n["_title"] = wrap_text(n.get("title") or "", inner, PATH_TITLE_PT, font)
        assets = [a for a in (n.get("assets") or []) if a]
        on = ""
        if assets:
            on = "on " + assets[0] + (f" +{len(assets) - 1}" if len(assets) > 1 else "")
            if text_width(on, PATH_META_PT, font) > inner and len(assets) > 1:
                more = f" +{len(assets) - 1}"
                on = ellipsize("on " + assets[0], inner - text_width(more, PATH_META_PT, font),
                               PATH_META_PT, font) + more
            else:
                on = ellipsize(on, inner, PATH_META_PT, font)
        n["_on"] = on
        led = [r for r in (n.get("led") or []) if r]
        n["_led"] = ellipsize("Led to " + ", ".join(led), inner, PATH_META_PT, font) if led else ""
        outcome = n.get("outcome") or "not_assessed"
        n["_det"] = (ellipsize(n.get("detection") or "", inner - 9, PATH_META_PT, font, 600)
                     if n.get("detection") and outcome in PATH_OUTCOME else "")
    lines_t = max(len(n["_title"]) for n in nodes)
    meta = max(int(bool(n["_on"])) + int(bool(n["_led"])) + int(bool(n["_det"])) for n in nodes)
    box_h = 7 + PATH_META_LINE + lines_t * PATH_LINE + meta * PATH_META_LINE + 5
    tagged = any(n.get("role") for n in nodes)
    tag_h = PATH_TAG_H if tagged else 0.0
    vgap = PATH_VGAP + (5.0 if tagged else 0.0)      # room for a tag over a lower box

    # Positions, band by band.
    y0 = 0.0
    band_bottom: dict[int, float] = {}
    for b in range(bands):
        cs = [c for c in range(b * per, min((b + 1) * per, ncols)) if c in cols]
        rows = max((len(cols[c]) for c in cs), default=1)
        band_h = tag_h + rows * box_h + (rows - 1) * vgap
        for c in cs:
            ids = cols[c]
            col_h = len(ids) * box_h + (len(ids) - 1) * vgap
            top = y0 + tag_h + (band_h - tag_h - col_h) / 2
            for i, nid in enumerate(ids):
                n = by_id[nid]
                n["x"] = pad + (c - b * per) * (box_w + PATH_HGAP)
                n["y"] = top + i * (box_h + vgap)
                n["band"] = b
        band_bottom[b] = y0 + band_h
        y0 += band_h + PATH_BAND_GAP
    height = y0 - PATH_BAND_GAP + 2
    out_w = 2 * pad + per * box_w + (per - 1) * PATH_HGAP
    if max_height is not None and height > max_height:
        return None

    out = _svg_open(out_w, height, title, pal, "rw-attack-path")
    # Edges first, under the boxes; each ends in an arrowhead at the box's left.
    lane: dict[int, int] = {}
    for e in edges:
        a, t = by_id[e["s"]], by_id[e["t"]]
        colour, sw, dash = PATH_EDGE.get(e.get("kind"), PATH_EDGE["chain"])
        d = f' stroke-dasharray="{dash}"' if dash else ""
        sx, sy = a["x"] + box_w, a["y"] + box_h / 2
        tx, ty = t["x"], t["y"] + box_h / 2
        if t["band"] > a["band"]:
            # Into a later band: out to the column gap, down to the gap under
            # this band, across, down beside the target, in.
            k = lane.get(a["band"], 0)
            lane[a["band"]] = k + 1
            gy = band_bottom[a["band"]] + PATH_BAND_GAP / 2 + (k % 4) * 3 - 4.5
            gx1 = sx + PATH_HGAP / 2
            gx2 = tx - PATH_HGAP / 2
            pts = [(sx, sy), (gx1, sy), (gx1, gy), (gx2, gy), (gx2, ty), (tx - 4, ty)]
            path = "M" + "L".join(f"{_n(x)} {_n(y)}" for x, y in pts)
        else:
            mx = (sx + tx) / 2
            path = f"M{_n(sx)} {_n(sy)}C{_n(mx)} {_n(sy)} {_n(mx)} {_n(ty)} {_n(tx - 4)} {_n(ty)}"
        out.append(f'<path d="{path}" fill="none" stroke="{colour}" stroke-width="{_n(sw)}"{d}/>')
        out.append(f'<path d="M{_n(tx)} {_n(ty)}L{_n(tx - 5.5)} {_n(ty - 3.2)}L{_n(tx - 5.5)} {_n(ty + 3.2)}Z" '
                   f'fill="{colour}"/>')
    for n in nodes:
        colour = _node_colour(n, pal)
        x, y = n["x"], n["y"]
        hl = bool(n.get("hl"))
        role = {"start": "START", "objective": "OBJECTIVE"}.get(n.get("role") or "")
        if role:
            out.append(_text(x, y - 3.5, role, size=PATH_META_PT, fill=pal["rw-ink"], weight=700))
        out.append(f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(box_w)}" height="{_n(box_h)}" rx="3" '
                   f'fill="#ffffff" stroke="{colour}" stroke-width="{"2.4" if hl else "1"}"/>')
        out.append(f'<rect x="{_n(x)}" y="{_n(y)}" width="3.2" height="{_n(box_h)}" fill="{colour}"/>')
        ly = y + 7 + PATH_META_PT
        if n["_head"]:
            out.append(_text(x + PATH_PAD_X, ly, n["_head"], size=PATH_META_PT, fill=pal["rw-mute"], weight=600))
        if hl:
            cw = n["_chip"]
            cx = x + box_w - 4 - cw
            out.append(f'<rect x="{_n(cx)}" y="{_n(ly - PATH_META_PT + 0.2)}" width="{_n(cw)}" '
                       f'height="{_n(PATH_META_PT + 2)}" '
                       f'rx="2" fill="{pal.sev("CRITICAL")}"/>')
            out.append(_text(cx + cw / 2, ly, "FIX", size=PATH_META_PT, fill="#ffffff", weight=700,
                             anchor="middle"))
        if n["_head"] or hl:
            ly += PATH_LINE + 0.5
        for line in n["_title"]:
            out.append(_text(x + PATH_PAD_X, ly, line, size=PATH_TITLE_PT, fill=pal["rw-ink"]))
            ly += PATH_LINE
        ly += 0.5 - PATH_LINE + PATH_META_LINE
        if n["_on"]:
            out.append(_text(x + PATH_PAD_X, ly, n["_on"], size=PATH_META_PT, fill=pal["rw-mute"]))
            ly += PATH_META_LINE
        if n["_led"]:
            out.append(_text(x + PATH_PAD_X, ly, n["_led"], size=PATH_META_PT, fill=pal["rw-body"]))
            ly += PATH_META_LINE
        if n["_det"]:
            oc = PATH_OUTCOME.get(n.get("outcome")) or pal["rw-medium"]
            out.append(f'<circle cx="{_n(x + PATH_PAD_X + 3)}" cy="{_n(ly - 3)}" r="2.6" fill="{oc}"/>')
            out.append(_text(x + PATH_PAD_X + 9, ly, n["_det"], size=PATH_META_PT, fill=oc, weight=600))
    out.append("</svg>")
    return "\n".join(out), out_w, height
