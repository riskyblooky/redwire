"""Fixes that break the attack paths (review §7.1, ``blocks/fix_priorities.py``).

- the minimum vertex cut (``utils/reports/attack_paths.py``) on small graphs
  with known answers: a bottleneck, parallel paths, ties broken by severity
  then assets then reference, disconnected parts, entry points from
  attacker nodes, paths through no finding, withdrawn findings, cycles;
- the block: headline, rows, the paths each fix breaks, the empty state
  and hide_when_empty;
- disclosure: a finding the report does not hold is never named (no
  reference, no title, not in the graph); a neutral note when the cut
  holds one;
- the starting layouts get it after the attack narrative.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from tests.report_factories import _engagement, _finding, _tc, pdf_pages_text
from utils.reports import attack_paths as ap
from utils.reports import blocks
from utils.reports.blocks import legacy
from utils.reports.content import build_report_document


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


def _ids(res):
    return [n[1] for n in res.cut]


# ── the cut ─────────────────────────────────────────────────────────────────

def test_single_bottleneck_is_the_whole_answer():
    # T1 → F1 → T2 → F3 and T1 → F2 → T2: every path ends through F3.
    edges = [(T("1"), F("1")), (F("1"), T("2")), (T("1"), F("2")), (F("2"), T("2")), (T("2"), F("3"))]
    res = ap.min_fix_set(edges, findings={"1": {"severity": "CRITICAL"}, "2": {"severity": "CRITICAL"},
                                          "3": {"severity": "LOW"}})
    assert _ids(res) == ["3"]
    assert res.sources == [T("1")] and res.targets == [F("3")]
    assert len(res.paths) == 2 and res.breaks[F("3")] == [0, 1]


def test_parallel_paths_need_one_fix_each():
    edges = [(T("1"), F("1")), (F("1"), T("9")), (T("1"), F("2")), (F("2"), T("9")),
             (T("1"), F("3")), (F("3"), T("9"))]
    res = ap.min_fix_set(edges, findings={k: {"severity": "HIGH"} for k in "123"})
    assert sorted(_ids(res)) == ["1", "2", "3"]


def test_three_fixes_break_a_wider_graph():
    # Two entry test cases fan out to five findings that funnel through
    # three: the smallest set is the three, not the five.
    edges = [(T("a"), F("x1")), (T("a"), F("x2")), (T("a"), F("x3")), (T("b"), F("x4")), (T("b"), F("x5")),
             (F("x1"), F("y1")), (F("x2"), F("y1")), (F("x3"), F("y2")), (F("x4"), F("y2")), (F("x5"), F("y3")),
             (F("y1"), T("da")), (F("y2"), T("da")), (F("y3"), T("db"))]
    res = ap.min_fix_set(edges, findings={k: {"severity": "HIGH"} for k in
                                          ("x1", "x2", "x3", "x4", "x5", "y1", "y2", "y3")})
    # x5 and y3 tie (same severity, one path): the id decides.
    assert sorted(_ids(res)) == ["x5", "y1", "y2"]
    assert len(res.paths) == 5


@pytest.mark.parametrize("meta, want", [
    # Same size (one of two in series): higher severity wins.
    ({"1": {"severity": "LOW"}, "2": {"severity": "CRITICAL"}}, ["2"]),
    ({"1": {"severity": "HIGH"}, "2": {"severity": "MEDIUM"}}, ["1"]),
    # Same severity: fewer affected assets wins.
    ({"1": {"severity": "HIGH", "assets": 4}, "2": {"severity": "HIGH", "assets": 1}}, ["2"]),
    # All equal: the id decides (deterministic).
    ({"1": {"severity": "HIGH"}, "2": {"severity": "HIGH"}}, ["1"]),
])
def test_ties_prefer_severity_then_fewer_assets(meta, want):
    edges = [(T("s"), F("1")), (F("1"), F("2")), (F("2"), T("e"))]
    assert _ids(ap.min_fix_set(edges, findings=meta)) == want


def test_ties_prefer_a_finding_the_report_holds_then_its_reference():
    edges = [(T("s"), F("a")), (F("a"), F("b")), (F("b"), T("e"))]
    meta = {"a": {"severity": "HIGH"}, "b": {"severity": "HIGH"}}
    assert _ids(ap.min_fix_set(edges, findings=meta, in_document={"b"}, refs={"b": "F02"})) == ["b"]
    assert _ids(ap.min_fix_set(edges, findings=meta, in_document={"a", "b"},
                               refs={"a": "F07", "b": "F03"})) == ["b"]


def test_size_beats_severity():
    # One LOW bottleneck against two CRITICALs: the single fix wins.
    edges = [(T("s"), F("c1")), (T("s"), F("c2")), (F("c1"), F("low")), (F("c2"), F("low")), (F("low"), T("e"))]
    res = ap.min_fix_set(edges, findings={"c1": {"severity": "CRITICAL"}, "c2": {"severity": "CRITICAL"},
                                          "low": {"severity": "LOW"}})
    assert _ids(res) == ["low"]


def test_disconnected_parts_each_need_their_fix():
    edges = [(T("1"), F("a")), (F("a"), T("2")), (T("3"), F("b")), (F("b"), V("cred"))]
    res = ap.min_fix_set(edges, findings={"a": {"severity": "LOW"}, "b": {"severity": "LOW"}})
    assert sorted(_ids(res)) == ["a", "b"]
    assert res.sources == [T("1"), T("3")] and res.targets == [T("2"), V("cred")]


def test_attacker_entry_points_replace_in_degree_sources_in_their_part():
    # T0 → F1 → T1 → F2 → T2, but the attacker came in at T1: F1 is not on
    # any path from the entry; only F2 is.
    edges = [(T("0"), F("1")), (F("1"), T("1")), (T("1"), F("2")), (F("2"), T("2"))]
    meta = {"1": {"severity": "CRITICAL"}, "2": {"severity": "LOW"}}
    assert _ids(ap.min_fix_set(edges, entries=[T("1")], findings=meta)) == ["2"]
    # A second part with no entry still starts at its in-degree-0 nodes.
    edges2 = edges + [(T("x"), F("3")), (F("3"), T("y"))]
    res = ap.min_fix_set(edges2, entries=[T("1")], findings={**meta, "3": {"severity": "LOW"}})
    assert sorted(_ids(res)) == ["2", "3"] and T("x") in res.sources and T("0") not in res.sources


def test_a_path_through_no_finding_is_reported_not_infinite():
    edges = [(T("1"), V("cred")), (V("cred"), T("2")), (T("1"), F("a")), (F("a"), T("3"))]
    res = ap.min_fix_set(edges, findings={"a": {"severity": "HIGH"}})
    assert _ids(res) == ["a"]
    assert res.unbreakable == [[T("1"), V("cred"), T("2")]]
    assert res.paths == [[T("1"), F("a"), T("3")]]


def test_withdrawn_findings_pass_paths_through_and_are_never_cut():
    edges = [(T("1"), F("w")), (F("w"), F("real")), (F("real"), T("2")), (T("1"), F("w2")), (F("w2"), T("3"))]
    meta = {"w": {"severity": "CRITICAL", "excluded": True}, "real": {"severity": "LOW"},
            "w2": {"severity": "HIGH", "excluded": True}}
    res = ap.min_fix_set(edges, findings=meta)
    assert _ids(res) == ["real"]
    assert [T("1"), F("w2"), T("3")] in res.unbreakable


def test_a_cycle_does_not_hang_or_break_the_cut():
    edges = [(T("1"), F("a")), (F("a"), T("2")), (T("2"), F("b")), (F("b"), F("a")), (T("2"), F("c")),
             (F("c"), T("end"))]
    res = ap.min_fix_set(edges, findings={k: {"severity": "HIGH"} for k in "abc"})
    assert _ids(res) == ["a"]


def test_no_chain_is_empty():
    res = ap.min_fix_set([], findings={})
    assert res.cut == [] and res.empty


def test_the_cut_matches_brute_force_on_random_small_graphs():
    import itertools
    import random
    rng = random.Random(7)
    for _ in range(60):
        n = rng.randint(3, 8)
        nodes = [F(str(i)) if rng.random() < 0.6 else T(str(i)) for i in range(n)]
        edges = [(nodes[i], nodes[j]) for i in range(n) for j in range(i + 1, n) if rng.random() < 0.35]
        if not edges:
            continue
        meta = {nd[1]: {"severity": rng.choice(["CRITICAL", "HIGH", "LOW"])} for nd in nodes if nd[0] == "finding"}
        res = ap.min_fix_set(edges, findings=meta, max_paths=10_000)
        fixable = [nd for nd in {x for e in edges for x in e} if nd[0] == "finding"]
        # The smallest subset that meets every listed path through a finding.
        best = None
        for k in range(len(fixable) + 1):
            for combo in itertools.combinations(fixable, k):
                if all(any(x in combo for x in p) for p in res.paths):
                    best = k
                    break
            if best is not None:
                break
        assert len(res.cut) == best, (edges, res.cut)
        assert all(any(x in res.cut for x in p) for p in res.paths)


# ── the block ───────────────────────────────────────────────────────────────

def _blk(kind, title="", options=None):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=legacy.section_type_for(kind),
                           title=title or kind, content="", options=options, content_ref_id=None,
                           classification_level=None, classification_suffix=None, page_break_before=False)


HIDDEN = "Zulu hidden low"


def _world():
    """Entry test case → two findings in series → objective test case, and a
    second path through a Low finding every layout below leaves out."""
    alpha = _finding("Alpha injection", "CRITICAL", cvss_score=9.8)
    bravo = _finding("Bravo roast", "HIGH", cvss_score=8.0)
    hidden = _finding(HIDDEN, "LOW", cvss_score=2.0)
    phish, da, side = _tc("Phish the helpdesk"), _tc("Domain admin"), _tc("Side door")
    edges = [(("testcase", phish.id), ("finding", alpha.id)), (("finding", alpha.id), ("finding", bravo.id)),
             (("finding", bravo.id), ("testcase", da.id)),
             (("testcase", phish.id), ("finding", hidden.id)), (("finding", hidden.id), ("testcase", side.id))]
    extras = {"attack_paths": {
        "edges": [{"s": list(s), "t": list(t)} for s, t in edges], "entries": [["testcase", phish.id]],
        "findings": {alpha.id: {"severity": "CRITICAL", "assets": 1}, bravo.id: {"severity": "HIGH", "assets": 1},
                     hidden.id: {"severity": "LOW", "assets": 0}}}}
    return (alpha, bravo, hidden), (phish, da, side), extras


def _layout(filters=None, fix_options=None, testcases=True):
    out = [_blk("findings_summary", "Summary", filters), _blk("finding_details", "Details", filters),
           _blk("fix_priorities", "Fixes that break the attack paths", fix_options)]
    if testcases:
        out.append(_blk("test_cases", "Tests"))
    return out


def _doc(sections, findings, testcases, extras):
    eng = _engagement()
    eng.last_report_number = None
    return build_report_document(eng, sections, findings, testcases, extras=extras)


def _prepared(doc):
    item = next(b for b in doc.blocks if b.kind == "fix_priorities")
    return blocks.get("fix_priorities").prepare(doc, item.spec)


def _pdf_text(sections, findings, testcases, extras):
    from utils.reports.paged import PagedReportGenerator
    pdf = PagedReportGenerator(_engagement(), sections, findings, testcases, [],
                               block_inputs={"extras": extras}).generate()
    return " ".join(pdf_pages_text(pdf))


def test_block_registry_and_options():
    b = blocks.get("fix_priorities")
    assert b.label == "Fixes that break the attack paths" and b.formats == ("pdf", "docx", "html")
    assert b.defaults()["show_paths"] is True and b.defaults()["paths_each"] == 5
    with pytest.raises(blocks.BlockOptionsError):
        blocks.validate_options("fix_priorities", {"paths_each": 0})
    with pytest.raises(blocks.BlockOptionsError):
        blocks.validate_options("fix_priorities", {"nope": 1})


def test_prepare_names_the_fix_and_its_paths():
    (alpha, bravo, hidden), tcs, extras = _world()
    doc = _doc(_layout(), [alpha, bravo, hidden], list(tcs), extras)
    data = _prepared(doc)
    refs = {f.id: f.ref for f in doc.findings}
    # Alpha (critical) is preferred over Bravo in the same series; the
    # hidden Low finding is the only fix on the side path.
    assert [r["ref"] for r in data["rows"]] == [refs[alpha.id], refs[hidden.id]]
    assert data["paths"] == 2 and data["unbreakable"] == 0 and not data["hidden"]
    t = {x.id: x.ref for x in doc.testcases}
    assert data["rows"][0]["paths"] == [f"{t[tcs[0].id]} → {refs[alpha.id]} → {refs[bravo.id]} → {t[tcs[1].id]}"]


def test_a_finding_outside_the_report_is_never_named():
    (alpha, bravo, hidden), tcs, extras = _world()
    crit_high = {"severities": ["CRITICAL", "HIGH"]}
    doc = _doc(_layout(crit_high), [alpha, bravo, hidden], list(tcs), extras)
    assert hidden.id not in {f.id for f in doc.findings}
    data = _prepared(doc)
    assert [r["ref"] for r in data["rows"]] == [doc.finding(alpha.id).ref]
    assert data["hidden"] is True
    # In the graph the hidden finding is gone (its neighbours joined).
    assert all(n["type"] != "finding" or n["ref"] in {f.ref for f in doc.findings} for n in data["graph"]["nodes"])
    text = _pdf_text(_layout(crit_high), [alpha, bravo, hidden], list(tcs), extras)
    assert HIDDEN not in text
    assert "outside the scope of this report" in text
    assert "Alpha injection" in text


def test_hidden_findings_read_as_an_ellipsis_in_paths():
    (alpha, bravo, hidden), tcs, extras = _world()
    # The hidden one sits on Alpha's path too: T → hidden → alpha → ...
    extras["attack_paths"]["edges"].append({"s": ["finding", hidden.id], "t": ["finding", alpha.id]})
    doc = _doc(_layout({"severities": ["CRITICAL", "HIGH"]}), [alpha, bravo, hidden], list(tcs), extras)
    data = _prepared(doc)
    assert any("…" in p for r in data["rows"] for p in r["paths"])
    assert all(hidden.title not in p for r in data["rows"] for p in r["paths"])


def test_count_only_layout_names_nothing():
    (alpha, bravo, hidden), tcs, extras = _world()
    doc = _doc([_blk("key_facts", "Facts"), _blk("fix_priorities", "Fixes")], [alpha, bravo, hidden],
               list(tcs), extras)
    data = _prepared(doc)
    assert data["rows"] == [] and data["hidden"] is True
    head, _note = blocks.get("fix_priorities").module.headline(data)
    assert "outside the scope of this report" in head


def test_rendered_block_headline_rows_and_graph():
    (alpha, bravo, hidden), tcs, extras = _world()
    text = _pdf_text(_layout(), [alpha, bravo, hidden], list(tcs), extras)
    assert "Fixing these 2 findings breaks every attack path used (2 attack paths from 1 starting point " \
           "to 2 objectives)." in " ".join(text.split())
    assert "Alpha injection" in text and HIDDEN in text


def test_headline_variants():
    head = blocks.get("fix_priorities").module.headline
    one = {"rows": [{"ref": "F01"}], "paths": 1, "sources": 1, "targets": 1}
    assert head(one)[0].startswith("Fixing this finding breaks every attack path used (1 attack path")
    unb = {**one, "unbreakable": 2}
    h, note = head(unb)
    assert "every attack path through a finding" in h and "2 paths run through no finding" in note
    assert head({"rows": [], "paths": 0, "unbreakable": 1})[0].startswith("No attack path runs through a finding")
    assert "more than 3 attack paths" in head({**one, "paths": 3, "truncated": True})[0]


def test_no_chain_prints_none_recorded_or_hides():
    (alpha, bravo, hidden), tcs, _ = _world()
    text = _pdf_text(_layout(), [alpha, bravo], list(tcs), {"attack_paths": {"edges": []}})
    assert "No attack paths recorded." in text
    text = _pdf_text(_layout(fix_options={"hide_when_empty": True}), [alpha, bravo], list(tcs),
                     {"attack_paths": {"edges": []}})
    assert "No attack paths recorded." not in text and "Fixes that break" not in text


def test_only_markdown_gets_a_preflight_note():
    from utils.report_preflight import block_notes
    notes = block_notes([_blk("fix_priorities", "Fixes")], "markdown")
    assert notes and notes[0]["kind"] == "block_unsupported" and "Fixes" in notes[0]["message"]
    for fmt in ("pdf", "docx", "html"):
        assert block_notes([_blk("fix_priorities", "Fixes")], fmt) == [], fmt


def test_starting_layouts_put_it_after_the_attack_narrative():
    from utils.reports.starting_layouts import by_slug
    for slug in ("internal-pentest", "red-team"):
        kinds = [b.kind for b in by_slug(slug).blocks]
        assert kinds[kinds.index("attack_narrative") + 1] == "fix_priorities", slug
    assert "fix_priorities" not in [b.kind for b in by_slug("external-pentest").blocks]
