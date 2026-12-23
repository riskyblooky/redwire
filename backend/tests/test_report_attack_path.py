"""The attack narrative's attack path view (``blocks/attack_narrative.py``,
``svg.path_figure``): the figure that replaced the whole-engagement
inventory as the default.

Pinned here:

- what the path is: the chain's weakly connected parts, a start where an
  attacker node points in (else no incoming link), an objective where the
  chain stops, plus the findings off the chain a step on it led to; with no
  chain, the test case → finding links; with neither, no path;
- disclosure: a finding the report leaves out is taken out of the path and
  its neighbours joined, so neither its title nor its reference prints, and
  a test case that led only to it shows no trace;
- text is never scaled: titles wrap by the theme font's own metrics within
  the box (at most three lines, then an ellipsis), every label is at least
  8.5 pt, and a wide path gets a landscape page or wraps onto a second row
  instead;
- boxes are ordered to cut crossings; the caption is built from the data
  with correct singular / plural; a path too tall for a page is split by
  objective, and at most ``MAX_FIGURES`` paths are drawn;
- the ``everything`` view keeps the old drawing (``unlinked_findings``
  applies to it only), and the fixes block's strip follows the same rules.
"""

from __future__ import annotations

import re
import tempfile
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from tests.report_factories import _engagement, _finding, _tc, pdf_pages_text
from utils.reports import blocks, svg
from utils.reports.blocks import attack_narrative as AN
from utils.reports.blocks import legacy


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


def F(x):
    return ("finding", x)


def T(x):
    return ("testcase", x)


def V(x):
    return ("vault_item", x)


def _blk(kind, title="", options=None):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=legacy.section_type_for(kind),
                           title=title or kind, content="", options=options, content_ref_id=None,
                           classification_level=None, classification_suffix=None, page_break_before=False)


# ── what the path is ────────────────────────────────────────────────────────

def test_a_chain_is_one_path_with_its_start_objective_and_side_findings():
    chain = [(T("1"), F("a")), (F("a"), T("2")), (T("2"), F("b"))]
    shown = {T("1"), T("2"), F("a"), F("b"), F("side")}
    comps = AN.path_components(chain, (), shown, {T("2"): [F("b"), F("side")]})
    assert len(comps) == 1
    c = comps[0]
    assert c["starts"] == {T("1")} and c["objectives"] == {F("b")}
    # A finding the step led to, off the chain: drawn beside it, never an objective.
    assert c["side"] == {F("side")} and (T("2"), F("side"), "discovered") in c["edges"]
    # One already on the chain gets no second (discovered) edge.
    assert (T("2"), F("b"), "discovered") not in c["edges"] and not c["fallback"]


def test_each_weakly_connected_part_is_its_own_path():
    chain = [(T("1"), F("a")), (T("2"), F("b")), (F("b"), F("c"))]
    shown = {T("1"), T("2"), F("a"), F("b"), F("c")}
    comps = AN.path_components(chain, (), shown, {})
    assert [sorted(c["nodes"]) for c in comps] == [[F("a"), T("1")], [F("b"), F("c"), T("2")]]
    assert comps[1]["starts"] == {T("2")} and comps[1]["objectives"] == {F("c")}


def test_an_attacker_entry_point_is_the_start_of_its_part():
    chain = [(T("1"), T("2")), (T("2"), F("a")), (T("0"), T("2"))]
    shown = {T("0"), T("1"), T("2"), F("a")}
    comps = AN.path_components(chain, [T("1")], shown, {})
    assert comps[0]["starts"] == {T("1")}


def test_a_finding_left_out_is_joined_over_never_drawn():
    # T1 → hidden → T2 → F a; T3 → hidden2 (the end of its chain).
    chain = [(T("1"), F("hidden")), (F("hidden"), T("2")), (T("2"), F("a")), (T("3"), F("hidden2"))]
    shown = {T("1"), T("2"), T("3"), F("a")}
    comps = AN.path_components(chain, (), shown, {})
    nodes = {n for c in comps for n in c["nodes"]}
    assert F("hidden") not in nodes and F("hidden2") not in nodes
    assert (T("1"), T("2"), "chain") in comps[0]["edges"]
    # T3 led only to a finding the report leaves out: no path, no box.
    assert T("3") not in nodes


def test_no_chain_falls_back_to_test_cases_and_their_findings():
    comps = AN.path_components([], (), {T("1"), F("a"), F("b")}, {T("1"): [F("a"), F("b")]})
    assert len(comps) == 1 and comps[0]["fallback"]
    assert comps[0]["starts"] == {T("1")} and comps[0]["objectives"] == {F("a"), F("b")}
    assert AN.path_components([], (), {T("1")}, {}) == []


# ── text: measured, wrapped, never shrunk ───────────────────────────────────

FONT = "'RW Plex Sans', 'RW Symbol', 'RW CJK', sans-serif"


def test_text_width_comes_from_the_font_metrics():
    assert svg.text_width("WWWW", 9, FONT) > svg.text_width("iiii", 9, FONT) * 2
    assert svg.text_width("abc", 18, FONT) == pytest.approx(svg.text_width("abc", 9, FONT) * 2)
    # Bold is wider than regular.
    assert svg.text_width("Domain admin", 9, FONT, 700) > svg.text_width("Domain admin", 9, FONT)


@pytest.mark.parametrize("text", [
    "Domain admin reachable through backup operators group membership",
    "A",
    "Supercalifragilisticexpialidociousvulnerabilityinthelegacyauthenticationgateway",
    "Weak password policy allows guessable VPN credentials on every externally reachable portal in the estate",
])
def test_wrapped_lines_fit_the_box_and_stop_at_three(text):
    width = 110.0
    lines = svg.wrap_text(text, width, 9, FONT)
    assert 1 <= len(lines) <= 3
    assert all(svg.text_width(line, 9, FONT) <= width for line in lines), lines
    joined = "".join(lines).replace(" ", "")
    if lines[-1].endswith("…"):
        assert len(lines) == 3 and text.replace(" ", "").startswith(joined[:-1])
    else:
        assert joined == text.replace(" ", "")                           # nothing lost when it fits
    if text.startswith("Supercal"):
        assert lines[-1].endswith("…")


def _sizes(svg_text):
    return [float(x) for x in re.findall(r'font-size="([\d.]+)"', svg_text)]


def _node(i, typ="finding", **kw):
    return {"id": f"n{i}", "type": typ, "ref": f"F{i:02d}" if typ == "finding" else f"T{i}",
            "title": "Kerberoastable service account with a weak password", "sev": "HIGH",
            "assets": ["NG-DC01"], **kw}


def _line(n):
    nodes = [_node(i, "testcase" if i % 2 == 0 else "finding") for i in range(n)]
    edges = [{"s": f"n{i}", "t": f"n{i + 1}", "kind": "chain"} for i in range(n - 1)]
    return nodes, edges


def test_the_figure_never_scales_and_labels_stay_legible():
    nodes, edges = _line(6)
    nodes[0]["role"] = "start"
    nodes[-1].update(role="objective", hl=True)
    out, w, h = svg.path_figure(nodes, edges, width=482)
    assert "scale(" not in out and "transform" not in out
    assert min(_sizes(out)) >= svg.PATH_META_PT
    assert w <= 482
    assert "START" in out and "OBJECTIVE" in out and ">FIX<" in out
    # Nothing that could fetch or run.
    assert not re.search(r"<(image|foreignObject|script|use)\b|href|style=", out)


def test_a_path_wider_than_the_page_wraps_onto_more_rows():
    nodes, edges = _line(9)
    one_row = svg.path_figure(nodes[:3], edges[:2], width=482)
    wrapped = svg.path_figure(nodes, edges, width=728)       # landscape: 5 a row
    assert wrapped[1] <= 728 and wrapped[2] > one_row[2] * 1.8
    assert svg.per_band(728) == 5 and svg.per_band(482) == 3
    # The edge into the second row is routed through the gap (straight segments).
    assert re.search(r'<path d="M[\d. ]+(L[\d. ]+){4,}"', wrapped[0])


def test_a_figure_taller_than_allowed_is_not_drawn():
    nodes, edges = _line(9)
    assert svg.path_figure(nodes, edges, width=482, max_height=150) is None


def test_boxes_are_ordered_to_cut_crossings():
    # a → (x, y); b → (y'), with the column order fighting the edges.
    nodes = [{"id": i, "type": "testcase"} for i in ("a", "b", "x", "y", "p", "q")]
    edges = [{"s": "a", "t": "q"}, {"s": "b", "t": "p"}, {"s": "q", "t": "x"}, {"s": "p", "t": "y"}]
    layer = {"a": 0, "b": 0, "p": 1, "q": 1, "y": 2, "x": 2}
    nodes = [nodes[0], nodes[1], nodes[4], nodes[5], nodes[2], nodes[3]]   # p before q, x before y
    before = {0: ["a", "b"], 1: ["p", "q"], 2: ["x", "y"]}
    assert svg._crossings(before, edges) == 2
    after = svg.order_columns(nodes, edges, layer)
    assert svg._crossings(after, edges) == 0


# ── the caption ─────────────────────────────────────────────────────────────

def _tcn(i, ts, outcome, role="", label=None):
    labels = {"detected": "Detected", "missed": "Not Detected", "partial": "Partially Detected"}
    return {"id": f"T{i}", "type": "testcase", "ref": f"T{i}", "title": f"Step {i}", "role": role,
            "ts": ts, "executed": True, "outcome": outcome, "detection": label or labels.get(outcome, "")}


def test_caption_tells_the_story_from_the_data():
    nodes = [_tcn(1, 0, "missed", "start"), _tcn(2, 90, "detected"), _tcn(3, 240, "missed"),
             {"id": "F01", "type": "finding", "ref": "F01", "title": "Domain Admin", "role": "objective", "hl": True}]
    assert AN.caption(nodes) == ("From “Step 1” to “Domain Admin” in 4 hours. 2 of 3 steps were not detected. "
                                 "Fixing F01 breaks this path.")


@pytest.mark.parametrize("outcomes, want", [
    (["missed"], "The step was not detected."),
    (["detected"], "The step was detected."),
    (["partial"], "The step was only partly detected."),
    (["missed", "detected"], "1 of 2 steps was not detected."),
    (["detected", "detected"], "All 2 steps were detected."),
    (["detected", "partial"], "All 2 steps were detected, 1 only partly."),
    (["missed", "missed", "partial"], "2 of 3 steps were not detected, 1 only partly."),
    (["missed", "not_assessed"], "The one assessed step was not detected."),
    (["missed", "detected", "not_assessed"], "1 of 2 assessed steps was not detected."),
])
def test_caption_detection_wording(outcomes, want):
    nodes = [_tcn(i, None, o, "start" if i == 0 else "objective" if i == len(outcomes) - 1 else "")
             for i, o in enumerate(outcomes)]
    assert want in AN.caption(nodes)


@pytest.mark.parametrize("minutes, want", [(1, "1 minute"), (45, "45 minutes"), (60, "1 hour"),
                                           (150, "2 hours"), (47 * 60, "47 hours"), (3 * 1440, "3 days")])
def test_elapsed_wording(minutes, want):
    assert AN.elapsed_text(minutes) == want


def test_caption_fixes_starts_objectives_and_hidden_fixes():
    s1, s2 = _tcn(1, None, "", "start"), _tcn(2, None, "", "start")
    a = {"id": "F01", "type": "finding", "ref": "F01", "title": "A", "role": "objective", "hl": True}
    b = {"id": "F02", "type": "finding", "ref": "F02", "title": "B", "role": "objective", "hl": True}
    c = {"id": "F03", "type": "finding", "ref": "F03", "title": "C", "hl": True}
    cap = AN.caption([s1, s2, a, b, c])
    assert cap.startswith("From 2 starting points to 2 objectives.")       # no dated step: no "in …"
    assert "Fixing F01, F02 and F03 breaks this path." in cap
    assert "together with fixes outside the scope of this report" in AN.caption([s1, a], hidden_fix=True)
    only_hidden = AN.caption([s1, dict(a, hl=False)], hidden_fix=True)
    assert "The fixes that break this path are outside the scope of this report." in only_hidden
    cred = {"id": "cred-1", "type": "vault_item", "ref": "", "title": "Credential", "role": "start"}
    assert AN.caption([cred, a]).startswith("From a credential to “A”.")


# ── the block, end to end ───────────────────────────────────────────────────

HIDDEN = "Zulu hidden low"


def _northgate(chain_kind="line"):
    """Eight findings (one Low left out by the Critical-High-Medium layouts),
    four test cases, a five-node chain."""
    vpn = SimpleNamespace(id="as-1", name="NG-VPN01", asset_type="HOST")
    dc = SimpleNamespace(id="as-2", name="NG-DC01", asset_type="HOST")
    ca = SimpleNamespace(id="as-3", name="NG-CA01", asset_type="HOST")
    f = [_finding("Weak password policy allows guessable VPN credentials", "HIGH", cvss_score=8.1, assets=[vpn]),
         _finding("Kerberoastable service account", "HIGH", cvss_score=7.5, assets=[dc]),
         _finding("ESC8 relay to AD CS", "CRITICAL", cvss_score=9.0, assets=[ca]),
         _finding("LLMNR poisoning possible", "MEDIUM", cvss_score=5.3, assets=[dc]),
         _finding("Domain admin through backup operators", "CRITICAL", cvss_score=9.6, assets=[dc]),
         _finding(HIDDEN, "LOW", cvss_score=3.1),
         _finding("SMB signing not required", "MEDIUM", cvss_score=5.9),
         _finding("Missing headers", "MEDIUM")]
    d = datetime(2026, 12, 1, 9, 12)
    t = [_tc("Password spray the VPN", is_executed=True, is_successful=True, executed_at=d,
             detection_result="NOT_DETECTED", findings=[f[0]]),
         _tc("Kerberoast from the foothold", is_executed=True, is_successful=True,
             executed_at=d + timedelta(hours=1, minutes=28), detection_result="DETECTED", findings=[f[1], f[3]]),
         _tc("Relay to AD CS", is_executed=True, is_successful=True, executed_at=d + timedelta(hours=2),
             detection_result="NOT_DETECTED", findings=[f[2], f[5]]),
         _tc("DCSync", is_executed=True, is_successful=True, executed_at=d + timedelta(hours=4),
             detection_result="NOT_DETECTED", findings=[f[4]])]

    def e(a, b):
        return {"source_type": "testcase" if a in t else "finding", "source_id": a.id,
                "target_type": "testcase" if b in t else "finding", "target_id": b.id}
    chain = {"line": [e(t[0], f[0]), e(f[0], t[1]), e(t[1], f[1]), e(f[1], t[3]), e(t[3], f[4])],
             "short": [e(t[0], f[0])],
             "none": [],
             # The relay led on to the hidden finding only.
             "hidden": [e(t[0], f[0]), e(f[0], t[2]), e(t[2], f[5]), e(f[5], f[4])]}[chain_kind]
    paths = {"edges": [{"s": [c["source_type"], c["source_id"]], "t": [c["target_type"], c["target_id"]]}
                       for c in chain], "entries": [],
             "findings": {x.id: {"severity": x.severity, "assets": len(x.assets)} for x in f}}
    return f, t, {"chain": chain, "attack_paths": paths}


NO_LOW = {"severities": ["CRITICAL", "HIGH", "MEDIUM"]}


def _layout(narrative=None, summary=NO_LOW, testcases=True):
    """The narrative, a findings summary and (the steps of a path are test
    cases, which a report holds only when a block brings them in) a test
    cases block."""
    return [_blk("attack_narrative", "Attack narrative", {"mode": "graph", **(narrative or {})}),
            _blk("findings_summary", "Summary of findings", summary)] + (
        [_blk("test_cases", "Test cases")] if testcases else [])


def _gen(sections, findings, testcases, extras, **kw):
    from utils.reports.paged import PagedReportGenerator
    return PagedReportGenerator(_engagement(), sections, findings, testcases, [], block_inputs={"extras": extras},
                                **kw)


def _view(sections, findings, testcases, extras):
    """The attack narrative block as the template gets it (no PDF)."""
    from utils.reports.paged.job import build_job
    from utils.reports.paged.view import build_view
    gen = _gen(sections, findings, testcases, extras)
    job = build_job(gen, tempfile.mkdtemp())
    ctx = build_view(job, {})
    return next((b for b in ctx["blocks"] if b["kind"] == "attack_narrative"), None), ctx, job


def test_northgate_draws_one_path_with_times_detection_and_the_fix():
    f, t, extras = _northgate()
    b, ctx, job = _view(_layout(), f, t, extras)
    assert len(b["figures"]) == 1
    fig = b["figures"][0]
    out = str(fig["svg"])
    # Five chain nodes and the side finding the Kerberoast step led to.
    for title in ("Password spray the VPN", "Kerberoast from the foothold", "DCSync",
                  "LLMNR poisoning possible", "on NG-DC01", "09:12", "Not Detected", ">FIX<"):
        assert title in out, title
    assert fig["landscape"] is True                     # six columns: a landscape page
    assert fig["caption"] == ("From “Password spray the VPN” to “Domain admin through backup operators” in "
                              "4 hours. 2 of 3 steps were not detected. Fixing F01 breaks this path.")
    # Everything else is one line, with a link to the summary that lists them.
    assert b["others"] == "3 other findings are not part of an attack path."
    assert b["others_link"]["title"] == "Summary of findings"
    assert not ctx["notes"]


def test_the_figure_is_on_a_landscape_page_and_text_is_in_the_pdf():
    import io
    from pypdf import PdfReader
    f, t, extras = _northgate()
    pdf = _gen(_layout(), f, t, extras).generate()
    pages = PdfReader(io.BytesIO(pdf)).pages
    texts = pdf_pages_text(pdf)
    on = next(i for i, x in enumerate(texts) if "Figure 1." in x)
    box = pages[on].mediabox
    assert box.width > box.height
    assert "Kerberoast from the foothold" in texts[on] and "See Summary of findings" in " ".join(texts[on].split())
    # The summary that follows is back on a portrait page.
    later = next(i for i, x in enumerate(texts) if "Findings Summary" in x or "FINDINGS SUMMARY" in x.upper())
    assert pages[later].mediabox.width < pages[later].mediabox.height


def test_a_short_path_stays_on_a_portrait_page():
    f, t, extras = _northgate("short")
    b, _ctx, _job = _view(_layout(), f, t, extras)
    assert [fig["landscape"] for fig in b["figures"]] == [False]


def test_a_finding_left_out_never_prints_and_its_step_shows_no_trace():
    f, t, extras = _northgate("hidden")
    b, ctx, job = _view(_layout(), f, t, extras)
    held = {x["ref"] for x in job["context"]["findings"]}
    assert HIDDEN not in str(b) and HIDDEN not in str(job["paged"]["blocks"])
    fig = b["figures"][0]
    out = str(fig["svg"])
    # Relay to AD CS → (left out) → Domain admin: joined, the relay leads
    # straight on; no box, no reference, no title of the left-out finding.
    assert "Relay to AD CS" in out and "Domain admin through backup operators" in out
    refs = set(re.findall(r">(F\d\d)\b", out))
    assert refs and refs <= held
    data = next(x for x in job["paged"]["blocks"] if x["kind"] == "attack_narrative")["data"]["path"]
    assert {n["ref"] for g in data["figures"] for n in g["nodes"] if n["type"] == "finding"} <= held
    text = " ".join(pdf_pages_text(_gen(_layout(), f, t, extras).generate()))
    assert HIDDEN not in text


def test_the_cross_reference_only_where_the_summary_lists_them_all():
    f, t, extras = _northgate()
    crit = {"severities": ["CRITICAL"]}
    b, _c, _j = _view([*_layout(summary=crit), _blk("finding_details", "Details", NO_LOW)], f, t, extras)
    assert b["others_link"]["title"] == "Details"
    b, _c, _j = _view([_blk("attack_narrative", "N", {"mode": "graph"}), _blk("finding_details", "D", crit),
                       _blk("findings_summary", "S", {"severities": ["HIGH", "MEDIUM", "CRITICAL"]})], f, t, extras)
    assert b["others_link"]["title"] == "S"
    b, _c, _j = _view([_blk("attack_narrative", "N", {"mode": "graph"}),
                       _blk("finding_details", "D", {"severities": ["CRITICAL", "HIGH"]}),
                       _blk("findings_summary", "S", {"severities": ["HIGH", "MEDIUM"]})], f, t, extras)
    assert b["others_link"] is None and b["others"].endswith("not part of an attack path.")


def test_no_chain_uses_test_cases_and_says_so():
    f, t, extras = _northgate("none")
    b, _c, _j = _view(_layout(), f, t, extras)
    assert b["intro"].startswith("No attack chain was recorded")
    assert len(b["figures"]) == 4            # each test case led to findings the report holds
    # No chain, no fix set (the fixes block has none either).
    assert all(">FIX<" not in str(fig["svg"]) and "Fixing" not in fig["caption"] for fig in b["figures"])


def test_nothing_to_draw_leaves_the_block_out_and_says_why():
    f, t, extras = _northgate("none")
    loose = [_tc("Unrelated step")]
    # Graph only: left out, as the old graph was when it had nothing to draw.
    b, _c, _j = _view(_layout(), f, loose, extras)
    assert b is None
    # With the timeline: one line saying why, then the timeline.
    b, _c, _j = _view(_layout({"mode": "both"}), f, loose, extras)
    assert b["figures"] == [] and b["no_path"].startswith("No attack path was recorded")
    # The builder's preview says why the report leaves the block out.
    from utils.reports.paged.job import build_job
    from utils.reports.paged.view import build_view
    gen = _gen(_layout(), f, loose, extras)
    gen.limit_items = 3
    ctx = build_view(build_job(gen, tempfile.mkdtemp()), {})
    b = next(x for x in ctx["blocks"] if x["kind"] == "attack_narrative")
    assert b["preview_note"].startswith("Nothing to draw, so the report leaves this block out")


def test_without_test_cases_the_path_runs_through_findings_only():
    """A layout that holds no test cases never prints one (the disclosure
    rule the old graph kept): the path is joined over its test cases."""
    f, t, extras = _northgate()
    b, _c, job = _view(_layout(testcases=False), f, t, extras)
    assert job["context"]["testcases"] == []
    out = str(b["figures"][0]["svg"])
    for title in ("Password spray the VPN", "Kerberoast from the foothold", "DCSync"):
        assert title not in out and title not in b["figures"][0]["caption"]
    assert "Weak password policy" in out and "Domain admin through backup operators" in out
    assert b["figures"][0]["caption"].startswith("From “Weak password policy allows guessable VPN credentials” to")
    # A chain of test cases only: nothing to draw, and the preview says why.
    _f, t2, _x = _northgate()
    chain = [{"source_type": "testcase", "source_id": t2[0].id, "target_type": "testcase", "target_id": t2[1].id}]
    data = AN.prepare_path(_doc_for(_layout(testcases=False), f, t2, {"chain": chain}))
    assert data["figures"] == [] and data["chain"] and not data["testcases"]


def _doc_for(sections, findings, testcases, extras):
    from utils.reports.content import build_report_document
    eng = _engagement()
    eng.last_report_number = None
    return build_report_document(eng, sections, findings, testcases, extras=extras)


def test_a_path_too_tall_is_split_by_objective_then_folded():
    # One step leading to eighteen findings on the chain: one column of 18.
    fs = [_finding(f"Finding {i:02d}", "HIGH") for i in range(18)]
    root = _tc("Spray", is_executed=True, executed_at=datetime(2026, 12, 1, 9), detection_result="DETECTED")
    chain = [{"source_type": "testcase", "source_id": root.id, "target_type": "finding", "target_id": x.id}
             for x in fs]
    b, ctx, _j = _view(_layout(summary=None), fs, [root], {"chain": chain})
    # Each objective its own figure, at most MAX_FIGURES, the rest counted.
    assert len(b["figures"]) == AN.MAX_FIGURES
    assert b["others"].startswith(f"{18 - AN.MAX_FIGURES} more attack paths are not drawn.")
    assert any("left out of the attack narrative" in n for n in ctx["notes"])


def test_side_findings_fold_into_their_step_when_the_column_is_too_tall():
    fig = {"nodes": [{"id": "T1", "type": "testcase", "ref": "T1", "title": "Spray", "role": "start"},
                     {"id": "F01", "type": "finding", "ref": "F01", "title": "A", "role": "objective"}]
                    + [{"id": f"F{i:02d}", "type": "finding", "ref": f"F{i:02d}", "title": "Side", "side": True}
                       for i in range(2, 20)],
           "edges": [{"s": "T1", "t": "F01", "kind": "chain"}]
                    + [{"s": "T1", "t": f"F{i:02d}", "kind": "discovered"} for i in range(2, 20)]}
    assert AN.fit_path(fig, page_size="a4") is None
    folded = AN._folded(fig)
    assert [n["id"] for n in folded["nodes"]] == ["T1", "F01"] and folded["nodes"][0]["led"][0] == "F02"
    out, _land = AN.fit_path(folded, page_size="a4")
    assert "Led to F02, F03" in out


def test_the_everything_view_keeps_the_old_graph_and_the_path_needs_no_theme_switch_off():
    f, t, extras = _northgate()
    b, _c, _j = _view(_layout({"view": "everything"}), f, t, extras)
    assert b["svg"] and "Attack graph:" in str(b["svg"]) and b["figures"] == []
    schema = blocks.get("attack_narrative").Options.model_json_schema()["properties"]
    assert schema["view"]["default"] == "path" and schema["view"]["enum"] == ["path", "everything"]
    assert schema["unlinked_findings"]["description"].startswith("Everything graph only")
    from utils.reports.paged.job import build_job
    from utils.reports.paged.view import build_view
    gen = _gen(_layout(), f, t, extras, theme=SimpleNamespace(show_attack_graph=False))
    ctx = build_view(build_job(gen, tempfile.mkdtemp()), {})
    assert not any(x["kind"] == "attack_narrative" for x in ctx["blocks"])


def test_both_puts_the_timeline_after_the_path():
    f, t, extras = _northgate()
    text = " ".join(pdf_pages_text(_gen(_layout({"mode": "both"}), f, t, extras).generate()))
    assert text.index("Figure 1.") < text.index("Times are UTC")


# ── the fixes block's strip ─────────────────────────────────────────────────

def test_fix_priorities_strip_uses_the_same_legible_boxes():
    f, t, extras = _northgate()
    layout = [_blk("fix_priorities", "Fixes"), _blk("findings_summary", "S", NO_LOW), _blk("test_cases", "T")]
    from utils.reports.paged.job import build_job
    from utils.reports.paged.view import build_view
    ctx = build_view(build_job(_gen(layout, f, t, extras), tempfile.mkdtemp()), {})
    b = next(x for x in ctx["blocks"] if x["kind"] == "fix_priorities")
    out = str(b["svg"])
    assert min(_sizes(out)) >= svg.PATH_META_PT and "scale(" not in out
    assert ">FIX<" in out and "START" in out and "OBJECTIVE" in out
