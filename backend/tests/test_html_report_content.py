"""Interactive HTML report: every page shows this engagement's data. No
sample content from the template design survives, text sections and
non-image evidence are included, and the page declares its charset."""

from __future__ import annotations

import json
import re

from models.report_layout import SectionType
from tests.report_factories import _LEVELS, _engagement, _evidence, _finding, _profile, _section, _tc
from utils.reports import HTMLReportGenerator


def _build(**kw):
    eng = _engagement(default="C")
    eng.scope, eng.objectives, eng.description = "Scope **text**", "Get DA", ""
    secs = [_section(SectionType.TEXT, "Methodology"), _section(SectionType.FINDINGS, "Findings"),
            _section(SectionType.TEXT, "Empty")]
    secs[0].content, secs[2].content = "We used **PTES**.", "  "
    f = _finding("SQLi", "CRITICAL", evidence=[_evidence(original_filename="dump.pcap",
                                                         description="traffic & creds")])
    gen = HTMLReportGenerator(eng, secs, [f], [_tc("T1")], [], None, marking_profile=_profile())
    return gen


def _payload(html: str) -> dict:
    m = re.search(r"window\.__REPORT__ = (.*?);\n", html, re.S)
    return json.loads(m.group(1).replace("<\\/", "</"))


def test_text_sections_are_pages_in_layout_order():
    data = _payload(_build().generate())
    assert [(p["title"], p["mark"]) for p in data["pages"]] == [("Methodology", "(U)")]
    assert "<strong>PTES</strong>" in data["pages"][0]["html"]
    assert [t["view"] for t in data["toc"]] == ["page-0", "findings"]
    # Scope and objectives are not part of the layout (nor of the PDF).
    assert "Scope **text**" not in json.dumps(data) and "Get DA" not in json.dumps(data)


def test_non_image_evidence_is_listed_with_a_raw_caption():
    [ev] = _payload(_build().generate())["findings"][0]["ev"]
    assert ev["file"] == "dump.pcap" and "img" not in ev
    assert ev["cap"] == "traffic & creds"          # escaped once, by the template
    assert ev["mark"] == "(C)"


def test_no_template_sample_content_ships():
    html = _build().generate()
    for sample in ("Meridian", "meridianfinancial", "RW-2026-0431", "Okafor", "TLP:AMBER+STRICT",
                   "How one login became customer data", "1 of 7 fixed", "Kickoff &amp; recon"):
        assert sample not in html, sample
    assert html.startswith('<!DOCTYPE html>\n<html lang="en">\n<meta charset="utf-8">')


# ── layout, numbers, marking, theme (HTML report review 2026-12-06) ──────────

def _gen(sections, findings=(), testcases=(), cleanup=(), profile=None, theme=None, **kw):
    return HTMLReportGenerator(_engagement(default="C" if profile else None), list(sections), list(findings),
                               list(testcases), list(cleanup), theme, marking_profile=profile, **kw)


def _ca(title="Beacon"):
    from types import SimpleNamespace
    return SimpleNamespace(id="ca1", title=title, artifact_type="backdoor", status="removed", location="dc01",
                           description="**dropped**", cleanup_notes="removed by hand", findings=[], assets=[],
                           classification_level=None, classification_suffix=None)


def test_kinds_missing_from_the_layout_are_not_delivered():
    data = _payload(_gen([_section(SectionType.TEXT, "Intro")], [_finding("SQLi", "CRITICAL")],
                         [_tc("T")], [_ca()]).generate())
    assert data["findings"] == [] and data["testcases"] == [] and data["cleanup"] == []
    assert data["assets"] == [] and data["risk"]["n"] == 0 and data["tcStats"] is None
    assert "SQLi" not in json.dumps(data)


def test_toc_follows_layout_order_and_titles_and_summary_goes_to_overview():
    secs = [_section(SectionType.TESTCASES, "What we tried"), _section(SectionType.TEXT, "Executive Summary"),
            _section(SectionType.FINDINGS, "Issues"), _section(SectionType.TEXT, "Appendix")]
    secs[1].content, secs[3].content = "It went **well**.", "Extra"
    data = _payload(_gen(secs, [_finding("A")], [_tc("T")]).generate())
    assert [(t["view"], t["title"]) for t in data["toc"]] == [
        ("testcases", "What we tried"), ("findings", "Issues"), ("page-0", "Appendix")]
    assert data["summary"]["title"] == "Executive Summary" and "<strong>well</strong>" in data["summary"]["html"]


def test_executed_counts_only_executed_tests():
    tcs = [_tc("a", is_executed=True, is_successful=True), _tc("b"), _tc("c")]
    data = _payload(_gen([_section(SectionType.TESTCASES, "T")], testcases=tcs).generate())
    assert data["tcStats"] == {"total": 3, "executed": 1, "passed": 1, "failed": 0, "detected": 0,
                               "partial": 0, "missed": 0, "detection": False}
    assert [(t["st"], t["ex"]) for t in data["testcases"]] == [("pass", True), ("none", False), ("none", False)]


def test_risk_score_only_for_numeric_models():
    f1 = _finding("A", "HIGH", cvss_score=8.1)
    f2 = _finding("B", "LOW", cvss_score=2.0)
    risk = _payload(_gen([_section(SectionType.FINDINGS, "F")], [f2, f1]).generate())["risk"]
    assert risk == {"rating": "HIGH", "score": 8.1, "model": "CVSS 3.1", "n": 2}
    risk = _payload(_gen([_section(SectionType.FINDINGS, "F")], [_finding("C", "MEDIUM")]).generate())["risk"]
    assert risk["score"] is None and risk["rating"] == "MEDIUM"


def test_configured_status_label_and_category():
    from utils.status_roles import FindingStatuses
    st = FindingStatuses([{"key": "OPEN", "label": "Awaiting fix", "report_group": "open"}])
    f = _finding("A", category="Injection")
    row = _payload(_gen([_section(SectionType.FINDINGS, "F")], [f], finding_statuses=st).generate())["findings"][0]
    assert row["slabel"] == "Awaiting fix" and row["status"] == "open" and row["cat"] == "Injection"
    assert "cwe" not in row


def test_banner_colours_legend_and_marks_come_from_the_profile():
    f = _finding("A", classification_level="S")
    data = _payload(_gen([_section(SectionType.FINDINGS, "F")], [f], profile=_profile()).generate())
    mk = data["marking"]
    assert (mk["banner"], mk["bg"], mk["fg"]) == ("SECRET", "#C8102E", "#FFFFFF")
    assert mk["legend"][0] == ["UNCLASSIFIED", "#007A33", "#FFFFFF"] and mk["dist"] == "Handle with care"
    assert mk["agg"]["mark"] == "(S)" and data["findings"][0]["mc"] == "#C8102E"
    fields = {k: (v, c) for k, v, c in data["meta"]["fields"]}
    assert fields["Classification"] == ("SECRET", "#C8102E") and "Prepared by" not in fields


def test_payload_carries_levels_for_the_at_or_below_view():
    # the viewer's ?ceiling= filter needs each portion's level, the ladder in
    # rank order (profile order may differ) and the engagement default
    levels = [_LEVELS[2], _LEVELS[0], _LEVELS[3], _LEVELS[1]]
    f = _finding("A", classification_level="S")
    f.id = "uuid-a"
    annex = _section(SectionType.TEXT, "Annex", level="S")
    annex.content = "Crown jewels."
    b = _finding("B")
    b.id = "uuid-b"     # same severity as A: id breaks the tie, A first
    data = _payload(_gen([_section(SectionType.FINDINGS, "F"), annex],
                         [f, b], profile=_profile(levels=levels)).generate())
    mk = data["marking"]
    assert [lv[0] for lv in mk["levels"]] == ["U", "C", "S", "TS"] and mk["levels"][2][1:] == ["SECRET", 2, "#C8102E", "#FFFFFF"]
    assert mk["floor"] == "C"
    assert [(x["lv"], x["uid"]) for x in data["findings"]][0] == ("S", "uuid-a")
    assert data["findings"][1]["lv"] == "C"
    assert [(pg["title"], pg["lv"]) for pg in data["pages"]] == [("Annex", "S")]


def test_unmarked_report_has_no_marks():
    data = _payload(_gen([_section(SectionType.FINDINGS, "F")], [_finding("A")]).generate())
    assert data["marking"] == {} and data["findings"][0]["mark"] == "" and data["findings"][0]["mc"] is None


def test_cleanup_keeps_every_link_and_renders_markdown():
    from types import SimpleNamespace
    f = _finding("A")
    ca = _ca()
    ca.findings = [f]
    ca.assets = [SimpleNamespace(name="dc01"), SimpleNamespace(name="dc02")]
    secs = [_section(SectionType.FINDINGS, "F"), _section(SectionType.CLEANUP_ARTIFACTS, "C")]
    [row] = _payload(_gen(secs, [f], cleanup=[ca]).generate())["cleanup"]
    assert row["findings"] == ["F01"] and row["assets"] == ["dc01", "dc02"]
    assert "<strong>dropped</strong>" in row["note"] and "removed by hand" in row["notes"] and "owner" not in row


def test_chain_is_in_causal_order():
    from utils.reports.html_report import _chain_in_order
    edges = [{"s": "B", "t": "C"}, {"s": "A", "t": "B"}, {"s": "C", "t": "D"}]
    assert [e["s"] for e in _chain_in_order(edges)] == ["A", "B", "C"]
    cyc = [{"s": "X", "t": "Y"}, {"s": "Y", "t": "X"}]
    assert _chain_in_order(cyc) == cyc


def test_markdown_strikethrough_task_lists_and_unique_footnotes():
    gen = _gen([_section(SectionType.FINDINGS, "F")])
    out = gen._md("~~gone~~\n\n- [x] done\n- [ ] todo")
    assert "<del>gone</del>" in out and "☑ done" in out and "☐ todo" in out
    a, b = gen._md("x[^1]\n\n[^1]: n"), gen._md("y[^1]\n\n[^1]: n")
    ida, idb = (re.search(r'id="(fn[^"]+)"', h).group(1) for h in (a, b))
    assert ida != idb


def test_evidence_over_the_budget_is_listed_not_embedded(monkeypatch):
    import utils.reports.html_report as hr
    from types import SimpleNamespace

    class _S3:
        def download_fileobj(self, bucket, key, buf):
            buf.write(b"x" * 600)

    monkeypatch.setattr(hr, "HTML_REPORT_MAX_EMBED_BYTES", 1000)
    ev = [_evidence(filename=f"k{i}", mime_type="image/png", original_filename=f"s{i}.png") for i in range(2)]
    f = _finding("A", evidence=ev)
    gen = _gen([_section(SectionType.FINDINGS, "F")], [f])
    gen.storage = SimpleNamespace(s3=_S3(), bucket_name="b")
    evs = _payload(gen.generate())["findings"][0]["ev"]
    assert "img" in evs[0] and "img" not in evs[1] and evs[1]["file"] == "s1.png"


def test_theme_logo_and_colours_are_used_only_when_valid():
    import base64
    from types import SimpleNamespace
    png = base64.b64encode(b"\x89PNG\r\n\x1a\nrest").decode()
    theme = SimpleNamespace(primary_color="#123456", severity_critical_color="red;x", logo_base64=png,
                            cover_subtitle="Q4 test", footer_text="ACME internal", cover_title="Pen Test")
    data = _payload(_gen([_section(SectionType.FINDINGS, "F")], theme=theme).generate())
    assert data["theme"]["brand"] == "#123456" and data["theme"]["sev"] == {}
    assert data["theme"]["logo"].startswith("data:image/png;base64,")
    assert data["meta"]["subtitle"] == "Q4 test" and data["meta"]["footer"] == "ACME internal"
    svg = SimpleNamespace(logo_base64=base64.b64encode(b"<svg onload=x>").decode())
    assert _payload(_gen([_section(SectionType.FINDINGS, "F")], theme=svg).generate())["theme"]["logo"] is None


def test_viewer_assembles_from_its_sources():
    from utils.reports.html_template import assembled_template
    page = assembled_template()
    for marker in ("__REPORT_CSS__", "__REPORT_JS__", "__FONT_FACES__", "__LOGO_DATA_URI__"):
        assert marker not in page, marker
    assert page.count("@font-face") == 4 and page.count("<script>") == 1
    assert page.count("/*__REPORT_DATA__*/") == 1


def _png(w, h):
    import io
    import random
    from PIL import Image
    rnd = random.Random(1)   # noise: compresses badly, like a real screenshot
    im = Image.frombytes("RGB", (w, h), bytes(rnd.getrandbits(8) for _ in range(w * h * 3)))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def test_large_evidence_images_get_a_thumbnail_small_ones_dont():
    from types import SimpleNamespace
    big, small = _png(1400, 900), _png(200, 120)
    blobs = {"big": big, "small": small, "junk": b"\x89PNG not really"}

    class _S3:
        def download_fileobj(self, bucket, key, buf):
            buf.write(blobs[key])

    ev = [_evidence(filename=k, mime_type="image/png", original_filename=f"{k}.png") for k in blobs]
    gen = _gen([_section(SectionType.FINDINGS, "F")], [_finding("A", evidence=ev)])
    gen.storage = SimpleNamespace(s3=_S3(), bucket_name="b")
    b, s, j = _payload(gen.generate())["findings"][0]["ev"]
    assert b["th"].startswith("data:image/webp;base64,") and len(b["th"]) < len(b["img"]) / 4
    assert b["img"].startswith("data:image/png;base64,")      # full image still embedded, once
    assert "th" not in s and "th" not in j and j["img"]       # small or unreadable: tile shows the image
    # the thumbnail is within the payload's embed budget accounting
    assert gen._embedded > len(big) + len(small)
