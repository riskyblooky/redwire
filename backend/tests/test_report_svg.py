"""Inline SVG charts and the attack graph for the paged engine (utils/reports/svg.py).

Unit tests run without WeasyPrint. The one render check at the end skips
cleanly when it is not installed.
"""
from __future__ import annotations

import io
import xml.etree.ElementTree as ET  # parses our own generated strings only

import pytest

from utils.reports import svg as S
from utils.reports import tokens as T

NS = "{http://www.w3.org/2000/svg}"
ALLOWED_TAGS = {"svg", "title", "rect", "text", "path", "line", "circle", "g"}
HOSTILE = '</text><script>"&'


def _f(ref, title="Finding", sev="HIGH", assets=(), score=None, group="open"):
    return {"ref": ref, "title": title, "severity": sev, "status_group": group,
            "score": {"label": "CVSS 3.1", "numeric": score is not None, "value": score},
            "assets": [{"name": a, "type": "host"} for a in assets]}


def _ctx():
    return {
        "findings": [
            _f("F01", "Certificate template abuse", "CRITICAL", ["DC01", "CA01"], 9.8),
            _f("F02", HOSTILE, "HIGH", ["vpn"], 8.1),
            _f("F03", "Invoice IDOR", "MEDIUM", ["portal"], 5.0, "remediated"),
        ],
        "testcases": [
            {"ref": "T1", "title": "Spray", "status": "pass", "parent_ref": "", "findings": [{"ref": "F02"}]},
            {"ref": "T2", "title": "Templates", "status": "pass", "parent_ref": "T1", "findings": [{"ref": "F01"}]},
            {"ref": "T3", "title": "Gone", "status": "fail", "parent_ref": "T2",
             "findings": [{"ref": "F99"}]},                      # finding filtered out of the report
        ],
        "cleanup": [
            {"title": "Issued cert", "assets": ["CA01"], "finding_refs": ["F01"]},
            {"title": "Orphan", "assets": [], "finding_refs": ["F99"]},   # links to a dropped finding
        ],
        "counts": {"testcases": {"total": 3}},
    }


def _parse(svg: str) -> ET.Element:
    root = ET.fromstring(svg)
    assert root.tag == NS + "svg"
    return root


def _assert_clean(svg: str):
    """Only the drawing elements we emit; no style/href/event attributes."""
    root = _parse(svg)
    assert root[0].tag == NS + "title" and (root[0].text or "").strip()
    for el in root.iter():
        assert el.tag.startswith(NS) and el.tag[len(NS):] in ALLOWED_TAGS, el.tag
        for attr in el.attrib:
            local = attr.split("}")[-1].lower()
            assert local not in {"style", "href", "src"} and not local.startswith("on"), (el.tag, attr)
    low = svg.lower()
    for bad in ("<script", "<image", "<foreignobject", "<use", "href", "url(", "var(", "<style"):
        assert bad not in low, bad


def _texts(svg: str) -> list[str]:
    return [el.text or "" for el in _parse(svg).iter(NS + "text")]


def _all_outputs(ctx, tokens=None):
    counts = {"CRITICAL": 1, "HIGH": 1, "MEDIUM": 1}
    outs = [
        S.severity_bar_svg(counts, tokens=tokens),
        S.severity_donut_svg(counts, tokens=tokens),
        S.key_figures_svg(S.key_figures(ctx), tokens=tokens),
        S.attack_graph_svg(ctx, tokens=tokens),
        S.finding_graph_svg(ctx, "F02", tokens=tokens),
    ]
    assert all(outs)
    return outs


# ── Escaping and the element allowlist ────────────────────────────────

def test_hostile_title_appears_as_text_in_the_graphs():
    ctx = _ctx()
    for out in (S.attack_graph_svg(ctx), S.finding_graph_svg(ctx, "F02")):
        _assert_clean(out)
        assert HOSTILE in _texts(out)
        assert "&lt;/text&gt;&lt;script&gt;&quot;&amp;" in out


def test_every_output_is_clean_and_well_formed():
    for out in _all_outputs(_ctx()):
        _assert_clean(out)


def test_hostile_labels_in_figures_and_score_labels_are_escaped():
    figs = [{"value": "<b>9</b>", "label": 'a"b', "note": "x & y </text>"},
            {"value": "1", "label": "<script>alert(1)</script>"}]
    out = S.key_figures_svg(figs)
    _assert_clean(out)
    texts = _texts(out)
    assert "<b>9</b>" in texts and 'a"b' in texts and "x & y </text>" in texts
    ctx = _ctx()
    ctx["findings"][0]["score"]["label"] = "CVSS<svg onload=x>"
    ctx["findings"][1]["score"]["label"] = "CVSS<svg onload=x>"
    ctx["findings"][2]["score"]["label"] = "CVSS<svg onload=x>"
    out = S.key_figures_svg(S.key_figures(ctx))
    _assert_clean(out)
    assert any(t.startswith("CVSS<svg onload=x> up to") for t in _texts(out))


def test_xml_illegal_characters_are_dropped():
    ctx = _ctx()
    ctx["findings"][0]["title"] = "bell\x07 and nul\x00 end"
    out = S.attack_graph_svg(ctx)
    _assert_clean(out)
    assert "bell and nul end" in _texts(out)


def test_hostile_token_values_never_reach_attributes():
    bad = {"rw-critical": '#fff" onload="alert(1)', "rw-font-body": "x\"><script>",
           "rw-ink": "var(--x)", "rw-high": "#123456"}
    outs = _all_outputs(_ctx(), tokens=bad)
    for out in outs:
        _assert_clean(out)
        assert "onload" not in out and "<script" not in out
    root = _parse(outs[0])
    fills = [el.get("fill") for el in root.iter(NS + "rect")]
    assert "#b3142a" in fills and "#123456" in fills       # default critical kept, valid high used


def test_colours_and_fonts_come_from_tokens():
    tk = T.css_tokens({"schema_version": 2, "font_pair": "formal", "advanced": {"rw-low": "#0000ff"}})
    out = S.severity_bar_svg({"LOW": 2, "INFO": 1}, tokens=tk)
    root = _parse(out)
    assert root.get("font-family").startswith("'RW Liberation Serif'")
    assert [el.get("fill") for el in root.iter(NS + "rect")] == ["#0000ff", "#566472"]


# ── Charts ────────────────────────────────────────────────────────────

def test_bar_segments_are_proportional_and_fill_the_width():
    out = S.severity_bar_svg({"CRITICAL": 1, "HIGH": 3}, width=400)
    rects = list(_parse(out).iter(NS + "rect"))
    w = [float(r.get("width")) for r in rects]
    assert len(w) == 2 and abs(sum(w) + 1.4 - 400) < 0.05
    assert w[1] == pytest.approx(3 * w[0], rel=0.01)
    assert _texts(out) == ["1", "3"]
    assert "Critical 1, High 3, Medium 0, Low 0, Info 0" in _parse(out)[0].text


def test_bar_accepts_severity_rows_and_drops_unknown_or_bad_counts():
    rows = [{"severity": "HIGH", "count": 2}, {"severity": "BOGUS", "count": 5},
            {"severity": "low", "count": "x"}, {"severity": "INFO", "count": -3}]
    out = S.severity_bar_svg(rows)
    assert _texts(out) == ["2"]


def test_narrow_segments_drop_their_number():
    out = S.severity_bar_svg({"CRITICAL": 1, "INFO": 500}, width=300)
    assert _texts(out) == ["500"]


def test_donut_total_and_full_ring():
    out = S.severity_donut_svg({"HIGH": 4})
    _assert_clean(out)
    assert _texts(out) == ["4", "findings"]
    assert len(list(_parse(out).iter(NS + "path"))) == 2          # a full ring is two halves
    out = S.severity_donut_svg({"HIGH": 4, "LOW": 1}, total=7, caption="open")
    assert _texts(out)[:2] == ["7", "open"]


@pytest.mark.parametrize("fn", [S.severity_bar_svg, S.severity_donut_svg])
@pytest.mark.parametrize("data", [{}, None, [], {"CRITICAL": 0}])
def test_empty_counts_draw_an_empty_chart(fn, data):
    out = fn(data)
    _assert_clean(out)


def test_key_figures_from_context():
    figs = S.key_figures(_ctx())
    assert [(f["key"], f["value"]) for f in figs] == [
        ("rating", "Critical"), ("findings", "3"), ("assets", "4"), ("testcases", "3"), ("fixed", "1")]
    assert figs[0]["note"] == "CVSS 3.1 up to 9.8" and figs[0]["severity"] == "CRITICAL"


def test_key_figures_without_numeric_scores_and_mixed_models():
    ctx = _ctx()
    for f in ctx["findings"]:
        f["score"] = {"label": "Matrix", "numeric": False, "value": None}
    assert S.key_figures(ctx)[0]["note"] == "3 findings rated"
    ctx = _ctx()
    ctx["findings"][1]["score"]["label"] = "OWASP"
    assert S.key_figures(ctx)[0]["note"] == "Score up to 9.8"


def test_key_figures_empty():
    assert S.key_figures({}) == [] and S.key_figures({"findings": []}) == []
    _assert_clean(S.key_figures_svg([]))


# ── Attack graph ──────────────────────────────────────────────────────

def test_graph_model_has_every_entity_and_edge_kind():
    nodes, edges = S.build_attack_graph(_ctx())
    ids = {n["id"] for n in nodes}
    assert {"T1", "T2", "T3", "F01", "F02", "F03", "asset:0", "cleanup:0", "cleanup:1"} <= ids
    kinds = {(e["s"], e["t"], e["kind"]) for e in edges}
    assert ("T1", "T2", "subtest") in kinds and ("T2", "F01", "discovered") in kinds
    assert ("F01", "asset:0", "impacts") in kinds
    assert ("asset:1", "cleanup:0", "cleanup") in kinds            # via its asset CA01
    # Edges to a finding the report filtered out are dropped, not drawn.
    assert not any(e["t"] == "F99" or e["s"] == "F99" for e in edges)
    layer = S.layer_nodes(nodes, edges)
    assert layer["T1"] == 0 and layer["T2"] == 1 and layer["F01"] == 2 and layer["cleanup:0"] == 4


def test_chain_overlay_adds_vault_nodes_and_replaces_duplicate_discovered():
    chain = ([{"id": "vault_item-v1", "type": "vault_item", "label": "svc_sql creds"}],
             [{"s": "T2", "t": "F01", "kind": "chain"}, {"s": "F01", "t": "vault_item-v1", "kind": "chain"}],
             {("T2", "F01")})
    nodes, edges = S.build_attack_graph(_ctx(), chain)
    kinds = {(e["s"], e["t"], e["kind"]) for e in edges}
    assert ("T2", "F01", "discovered") not in kinds and ("T2", "F01", "chain") in kinds
    assert any(n["type"] == "vault_item" for n in nodes)
    out = S.attack_graph_svg(_ctx(), chain=chain)
    assert "svc_sql creds" in _texts(out)
    fn, fe = S.build_finding_graph(_ctx(), "F01", chain)
    assert {n["id"] for n in fn} == {"T2", "F01", "vault_item-v1"} and all(e["kind"] == "chain" for e in fe)


def test_finding_graph_without_chain():
    nodes, edges = S.build_finding_graph(_ctx(), "F01")
    assert [n["id"] for n in nodes] == ["T2", "T1", "F01", "asset:DC01", "asset:CA01", "cleanup:0"]
    assert ("asset:CA01", "cleanup:0", "cleanup") in {(e["s"], e["t"], e["kind"]) for e in edges}
    assert S.build_finding_graph(_ctx(), "F404") == ([], [])
    lone = {"findings": [_f("F01")], "testcases": [], "cleanup": []}
    assert S.finding_graph_svg(lone, "F01") is None


def test_small_or_empty_graphs_are_not_drawn():
    assert S.attack_graph_svg({}) is None
    assert S.attack_graph_svg({"findings": [_f("F01"), _f("F02")]}) is None      # two nodes
    assert S.graph_svg([], []) is None


def test_a_column_taller_than_twelve_falls_back():
    ok = {"findings": [_f(f"F{i:02d}") for i in range(12)]}
    assert S.attack_graph_svg(ok) is not None
    big = {"findings": [_f(f"F{i:02d}") for i in range(13)]}
    assert S.attack_graph_svg(big) is None
    nodes, edges = S.build_attack_graph(big)
    assert not S.graph_is_drawable(nodes, edges)


def test_wide_graphs_scale_down_to_the_width_and_stay_inside():
    ctx = {"findings": [_f("F01", assets=["a"])],
           "testcases": [{"ref": f"T{i}", "title": "t", "status": "pass",
                          "parent_ref": f"T{i-1}" if i else "", "findings": []} for i in range(9)],
           "cleanup": []}
    ctx["testcases"][-1]["findings"] = [{"ref": "F01"}]
    out = S.attack_graph_svg(ctx, width=400)
    root = _parse(out)
    assert root.get("width") == "400pt"
    g = root.find(NS + "g")
    scale = float(g.get("transform").split("scale(")[1].rstrip(")"))
    xs = [float(r.get("x")) + float(r.get("width")) for r in g.iter(NS + "rect")]
    assert max(xs) * scale + 1 <= 400


def test_cycles_do_not_hang():
    ctx = {"findings": [_f("F01")],
           "testcases": [{"ref": "T1", "title": "a", "status": "pass", "parent_ref": "T2", "findings": [{"ref": "F01"}]},
                         {"ref": "T2", "title": "b", "status": "pass", "parent_ref": "T1", "findings": []}],
           "cleanup": []}
    assert S.attack_graph_svg(ctx) is not None
    nodes, _ = S.build_finding_graph(ctx, "F01")
    assert {n["id"] for n in nodes} == {"T1", "T2", "F01"}


def test_output_is_deterministic():
    a = [*_all_outputs(_ctx())]
    b = [*_all_outputs(_ctx())]
    assert a == b
    assert "e-" not in "".join(x for out in a for x in _texts(out) if x.replace(".", "").isdigit())


# ── Rendered (only when WeasyPrint is installed) ──────────────────────

def test_rendered_text_is_extractable():
    weasyprint = pytest.importorskip("weasyprint", reason="WeasyPrint not installed in this image")
    pypdf = pytest.importorskip("pypdf")
    body = "".join(_all_outputs(_ctx()))
    pdf = weasyprint.HTML(string=f"<html><body>{body}</body></html>", base_url="rw-none:/").write_pdf()
    text = " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    assert HOSTILE in text and "Certificate template" in text and "Critical" in text


# ── Unlinked findings (attack narrative block option) ───────────────────────

def _scanner_ctx(n=20):
    """One test case led to F01; ``n`` scanner findings tied only to one host."""
    loose = [_f(f"F{i:02d}", sev="LOW" if i % 2 else "MEDIUM", assets=["web01"]) for i in range(2, n + 2)]
    return {"findings": [_f("F01", "Chain finding", "CRITICAL", ["dc01"])] + loose,
            "testcases": [{"ref": "T1", "title": "Spray", "status": "pass", "parent_ref": "",
                           "findings": [{"ref": "F01"}]}],
            "cleanup": []}


def test_show_draws_every_finding_so_a_scanner_import_is_too_tall():
    nodes, edges = S.build_attack_graph(_scanner_ctx(), unlinked="show")
    assert sum(n["type"] == "finding" for n in nodes) == 21
    assert S.tallest_column(nodes, edges) > S.MAX_GRAPH_ROWS
    assert S.attack_graph_svg(_scanner_ctx(), unlinked="show") is None


def test_group_puts_an_assets_loose_findings_in_one_box():
    nodes, edges = S.build_attack_graph(_scanner_ctx(), unlinked="group")
    groups = [n for n in nodes if n["type"] == "group"]
    assert len(groups) == 1 and groups[0]["label"] == "20 findings"
    assert groups[0]["sev"] == "MEDIUM" and groups[0]["did"] == "10 med · 10 low"
    assert {"s": groups[0]["id"], "t": "asset:1", "kind": "impacts"} in edges
    assert [n["id"] for n in nodes if n["type"] == "finding"] == ["F01"]
    assert S.attack_graph_svg(_scanner_ctx(), unlinked="group") is not None


def test_group_leaves_a_few_loose_findings_as_their_own_boxes():
    nodes, _ = S.build_attack_graph(_scanner_ctx(S.GROUP_AT), unlinked="group")
    assert not [n for n in nodes if n["type"] == "group"]
    assert sum(n["type"] == "finding" for n in nodes) == S.GROUP_AT + 1


def test_hide_leaves_out_loose_findings_and_assets_only_they_reached():
    ctx = _scanner_ctx()
    ctx["cleanup"] = [{"title": "Dropped file", "assets": ["web01"], "finding_refs": []}]
    nodes, edges = S.build_attack_graph(ctx, unlinked="hide")
    ids = {n["id"] for n in nodes}
    assert {n["id"] for n in nodes if n["type"] == "finding"} == {"F01"}
    assert "asset:1" in ids and "cleanup:0" in ids          # cleanup still hangs off web01
    del ctx["cleanup"][0]
    nodes, _ = S.build_attack_graph(ctx, unlinked="hide")
    assert "asset:1" not in {n["id"] for n in nodes}


def test_chain_findings_are_never_loose():
    ctx = _scanner_ctx()
    chain = ([], [{"s": "F01", "t": "F05"}], set())
    nodes, _ = S.build_attack_graph(ctx, chain, unlinked="hide")
    assert {n["id"] for n in nodes if n["type"] == "finding"} == {"F01", "F05"}


def test_unknown_unlinked_mode_means_show():
    assert S.build_attack_graph(_scanner_ctx(), unlinked="bogus") == S.build_attack_graph(_scanner_ctx())


def test_a_graph_that_fits_keeps_its_unlinked_test_cases():
    ctx = _scanner_ctx(2)
    ctx["testcases"].append({"ref": "T9", "title": "Lonely", "status": "fail", "parent_ref": "", "findings": []})
    nodes, _ = S.fit_attack_graph(ctx, unlinked="group")
    assert "T9" in {n["id"] for n in nodes}


def test_a_graph_too_tall_drops_what_nothing_links_before_giving_up():
    ctx = _scanner_ctx()
    ctx["testcases"] += [{"ref": f"T{i}", "title": "Lonely", "status": "fail", "parent_ref": "", "findings": []}
                         for i in range(2, 16)]
    nodes, edges = S.build_attack_graph(ctx, unlinked="group")
    assert not S.graph_is_drawable(nodes, edges)
    nodes, edges = S.fit_attack_graph(ctx, unlinked="group")
    assert S.graph_is_drawable(nodes, edges) and not {f"T{i}" for i in range(2, 16)} & {n["id"] for n in nodes}
    nodes, _ = S.fit_attack_graph(ctx, unlinked="show")
    assert "T2" in {n["id"] for n in nodes}                 # show never drops anything
