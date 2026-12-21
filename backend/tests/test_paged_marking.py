"""Portion-marking parity between the two PDF engines: the gate for making
the paged engine (WeasyPrint) the default (docs/report-engine-weasyprint.md
section 6, milestone M3).

The same assertions run against ``PDFReportGenerator`` (ReportLab) and
``PagedReportGenerator`` (WeasyPrint) through the ``engine`` parameter. Text
comes from ``pdf_pages_text`` (pypdf), which reads both engines' output.

- One test per row of the table in section 6.1, named after the row
  (``test_row05_cover_legend``). A row that only one engine can have says so.
- The engine-neutral marking assertions of the older suites (golden banner
  and portion marks, unmarked, R7 text-only layout, hostile titles).
- A marks inventory (section 6.3 item 4): every mark token on every page with
  the text next to it, attributed to the portion it marks. The paged
  engine's inventory must hold everything the content model says is marked;
  the two engines' inventories are compared, with the allowed differences
  listed (and why) in ``ALLOWED_DIFFERENCES``.
- Golden text per page for the paged engine (section 6.3 item 3), under
  ``tests/fixtures/reports/paged_<scheme>.txt``.

A paged case the engine cannot pass yet is marked
``xfail(strict=True, reason="M2: ...")``: it fails the suite the moment the
feature lands (XPASS), and the mark must then be removed. ReportLab cases are
never xfailed; a ReportLab failure is a real finding.

pypdf can return very small text letter-spaced ("D i s t r i b u t i o n"),
so mark comparisons squash whitespace (``_sq``).

After an intended change to the paged output:
    UPDATE_GOLDEN=1 python -m pytest tests/test_paged_marking.py -k golden
"""

from __future__ import annotations

import io
import os
import re
import uuid
from collections import Counter
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest

from models.report_layout import SectionType
from tests.report_factories import (GOLDEN_FIXED_NOW, _engagement, _evidence, _finding, _profile, _section, _tc,
                                    golden_report, pdf_pages_text)

GOLDEN = Path(__file__).parent / "fixtures" / "reports"
UPDATE = os.getenv("UPDATE_GOLDEN") == "1"


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    """Each test gets its own render slot key (the dev stack's Redis is shared)."""
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


# ── engines ─────────────────────────────────────────────────────────────────

def _generator(engine):
    if engine == "reportlab":
        from utils.reports import PDFReportGenerator
        return PDFReportGenerator
    from utils.reports.paged import PagedReportGenerator
    return PagedReportGenerator


def engines(paged_xfail: str | None = None, *, reportlab: bool = True, paged: bool = True):
    """The ``engine`` parametrisation: both engines, the paged one
    strict-xfailed while M2 has not built what the row needs."""
    out = []
    if reportlab:
        out.append(pytest.param("reportlab", id="reportlab"))
    if paged:
        marks = [pytest.mark.xfail(strict=True, reason=f"M2: {paged_xfail}")] if paged_xfail else []
        out.append(pytest.param("paged", id="paged", marks=marks))
    return out


BOTH = engines()


# ── fixtures in memory ──────────────────────────────────────────────────────

def _png(w=320, h=200, color=(10, 90, 200)) -> bytes:
    """A solid image (blue: unlike every level colour, and unlike white)."""
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


SOURCE_COLOR = (10, 90, 200)


class _Storage:
    """storage_service stand-in for both engines: ``s3.download_fileobj``."""

    bucket_name = "b"

    def __init__(self, files):
        self.files = files
        store = self

        class _S3:
            def download_fileobj(self, bucket, key, fh):
                if key not in store.files:
                    raise FileNotFoundError(key)
                fh.write(store.files[key])
        self.s3 = _S3()


def _cleanup(title, level=None, suffix=None, **over):
    base = dict(id=str(uuid.uuid4()), title=title, artifact_type="FILE", status="PENDING",
                location="C:\\Temp\\x.exe", description="Dropped during the test.", assets=[], findings=[],
                testcases=[], classification_level=level, classification_suffix=suffix, cleaned_at=None,
                cleaned_by=None, notes=None, cleanup_notes=None)
    base.update(over)
    return SimpleNamespace(**base)


def _findings_section():
    return [_section(SectionType.FINDINGS, "Findings")]


# Each scenario returns (generator kwargs, generator attributes). Built fresh
# per call; renders are cached per (engine, scenario, options) below.

def _sc_golden(scheme, **profile_over):
    kw = golden_report(scheme)
    if profile_over and kw["marking_profile"] is not None:
        # A copy: GOLDEN_PROFILES are shared module-level objects.
        kw["marking_profile"] = SimpleNamespace(**{**vars(kw["marking_profile"]), **profile_over})
    return kw


def _sc_cards(table_anchors=(), per_row=False):
    """Two findings with distinct suffixes, so each mark is countable."""
    findings = [_finding("Alpha finding", "CRITICAL", classification_level="C", classification_suffix="//ALPHA"),
                _finding("Bravo finding", "HIGH", classification_level="S", classification_suffix="//BRAVO")]
    return dict(engagement=_engagement(default="U"), sections=_findings_section(), findings=findings,
                testcases=[], marking_profile=_profile(table_mark_anchors=list(table_anchors),
                                                       table_per_row_marks=per_row))


def _sc_evidence(image_anchors=(), stamp=False, kind="image"):
    """One finding (S//F) with one evidence item marked (S//EV)."""
    if kind == "image":
        ev = _evidence(mime_type="image/png", filename="k1", original_filename="one.png", description="First capture",
                       classification_level="S", classification_suffix="//EV")
    elif kind == "broken":
        ev = _evidence(mime_type="image/png", filename="bad", original_filename="two.png",
                       description="Broken capture", classification_level="S", classification_suffix="//EV")
    else:
        ev = _evidence(mime_type="application/pdf", filename="k3", original_filename="log.pdf",
                       description="A log", classification_level="S", classification_suffix="//EV")
    f = _finding("Evidence host", "HIGH", classification_level="S", classification_suffix="//F", evidence=[ev])
    return dict(engagement=_engagement(default="U"), sections=_findings_section(), findings=[f], testcases=[],
                storage=_Storage({"k1": _png(), "bad": b"\x89PNG not an image"}),
                marking_profile=_profile(image_mark_anchors=list(image_anchors), stamp_images=stamp))


MD_IMAGE_ID = "5d0c2f4e-8a7b-4c33-9f00-000000000018"


def _sc_markdown(image_anchors=("CAPTION",), stamp=False, with_image=True):
    """A finding (S//MD) whose description holds an app image."""
    desc = "Before the shot." + (f"\n\n![shot](/api/markdown-images/{MD_IMAGE_ID})\n\n" if with_image else "\n\n")
    desc += "After the shot."
    f = _finding("Markdown host", "HIGH", classification_level="S", classification_suffix="//MD", description=desc)
    return dict(engagement=_engagement(default="U"), sections=_findings_section(), findings=[f], testcases=[],
                storage=_Storage({"md": _png()}),
                markdown_image_map={MD_IMAGE_ID: {"storage_key": "md", "content_type": "image/png"}},
                marking_profile=_profile(image_mark_anchors=list(image_anchors), stamp_images=stamp))


def _sc_inherit():
    """Evidence without a mark inherits the finding's; with one keeps its own."""
    f = _finding("Inherit host", "HIGH", classification_level="S", classification_suffix="//INH", evidence=[
        _evidence(description="inherited proof", original_filename="a.pdf"),
        _evidence(description="own proof", original_filename="b.pdf", classification_level="C"),
    ])
    return dict(engagement=_engagement(default="U"), sections=_findings_section(), findings=[f], testcases=[],
                marking_profile=_profile())


def _sc_aggregate(table_anchors=("TOP_LEFT",)):
    """Every portion explicitly marked; only aggregates carry the engagement
    default, whose suffix makes it findable."""
    eng = _engagement(default="C")
    eng.default_classification_suffix = "//AGG"
    findings = [_finding("Agg one", "HIGH", classification_level="S"),
                _finding("Agg two", "LOW", classification_level="U")]
    sec = _section(SectionType.FINDINGS, "Findings", level="U")
    return dict(engagement=eng, sections=[sec], findings=findings, testcases=[],
                marking_profile=_profile(table_mark_anchors=list(table_anchors)))


def _sc_headings(mode):
    """Unmarked structural headings under LOWEST or INHERIT (default C)."""
    return dict(engagement=_engagement(default="C"),
                sections=[_section(SectionType.TEXT, "Overview"), _section(SectionType.FINDINGS, "Findings")],
                findings=[_finding("Heading host", "HIGH", classification_level="S")], testcases=[],
                marking_profile=_profile(static_heading_marks=mode))


def _sc_testcases(table_anchors=(), per_row=False):
    tcs = [_tc("Alpha probe", classification_level="C", classification_suffix="//TCA", description="Probe A."),
           _tc("Bravo probe", classification_level="S", classification_suffix="//TCB", description="Probe B.")]
    return dict(engagement=_engagement(default="U"), sections=[_section(SectionType.TESTCASES, "Tests")],
                findings=[], testcases=tcs,
                marking_profile=_profile(table_mark_anchors=list(table_anchors), table_per_row_marks=per_row))


def _sc_cleanup(table_anchors=(), per_row=False):
    items = [_cleanup("Alpha implant", "C", "//CLA"), _cleanup("Bravo implant", "S", "//CLB")]
    return dict(engagement=_engagement(default="U"), sections=[_section(SectionType.CLEANUP_ARTIFACTS, "Cleanup")],
                findings=[], testcases=[], cleanup_artifacts=items,
                marking_profile=_profile(table_mark_anchors=list(table_anchors), table_per_row_marks=per_row))


def _sc_cover(marked, statement="Handle with care"):
    theme = SimpleNamespace(footer_text="PROPRIETARY-LABEL", show_cover_page=True)
    return dict(engagement=_engagement(default="U"), sections=_findings_section(),
                findings=[_finding("Cover host", "HIGH", classification_level="S")], testcases=[],
                theme=theme, marking_profile=_profile(distribution_statement=statement) if marked else None)


def _sc_rollup():
    """The highest mark is on one attachment only."""
    f = _finding("Rollup host", "LOW", classification_level="U", evidence=[
        _evidence(description="top proof", classification_level="TS")])
    return dict(engagement=_engagement(default="U"), sections=_findings_section(), findings=[f], testcases=[],
                marking_profile=_profile())


def _sc_inventory(per_row=False):
    """The golden IC engagement with evidence (an image and an attachment),
    table strips at the top left and the caption anchor."""
    kw = golden_report("ic")
    # A copy: GOLDEN_PROFILES are shared module-level objects.
    kw["marking_profile"] = SimpleNamespace(**{**vars(kw["marking_profile"]), "table_mark_anchors": ["TOP_LEFT"],
                                               "image_mark_anchors": ["CAPTION"], "table_per_row_marks": per_row})
    kw["findings"][1].evidence = [
        _evidence(mime_type="image/png", filename="k1", original_filename="q.png", description="Injected query"),
        _evidence(description="Server log", original_filename="log.pdf", classification_level="C"),
    ]
    kw["storage"] = _Storage({"k1": _png()})
    return kw


SCENARIOS = {
    "golden": _sc_golden, "cards": _sc_cards, "evidence": _sc_evidence, "markdown": _sc_markdown,
    "inherit": _sc_inherit, "aggregate": _sc_aggregate, "headings": _sc_headings, "testcases": _sc_testcases,
    "cleanup": _sc_cleanup, "cover": _sc_cover, "rollup": _sc_rollup, "inventory": _sc_inventory,
}


@lru_cache(maxsize=None)
def _cached(engine, name, args, kwargs):
    kw = SCENARIOS[name](*args, **dict(kwargs))
    gen = _generator(engine)(**kw)
    out = gen.generate()
    pdf = out.getvalue() if hasattr(out, "getvalue") else out
    return pdf, gen.doc


def render(engine, name, *args, **kwargs) -> bytes:
    return _cached(engine, name, args, tuple(sorted(kwargs.items())))[0]


def document(engine, name, *args, **kwargs):
    """The content model the render was built from."""
    return _cached(engine, name, args, tuple(sorted(kwargs.items())))[1]


# ── reading the PDF ─────────────────────────────────────────────────────────

def _sq(s: str) -> str:
    """Whitespace removed (small text can extract letter-spaced)."""
    return re.sub(r"\s+", "", s)


def pages(pdf) -> list[str]:
    return pdf_pages_text(pdf)


def body(pdf) -> str:
    return " ".join(pdf_pages_text(pdf))


def count(pdf, token) -> int:
    return _sq(body(pdf)).count(_sq(token))


def has(pdf, pattern, flags=0) -> bool:
    """A regex over the squashed text (write patterns without spaces)."""
    return re.search(pattern, _sq(body(pdf)), flags) is not None


def outline(pdf) -> list[str]:
    from pypdf import PdfReader
    out = []

    def walk(items):
        for it in items:
            if isinstance(it, list):
                walk(it)
            else:
                out.append(" ".join(it.title.split()))
    walk(PdfReader(io.BytesIO(pdf)).outline)
    return out


def metadata(pdf):
    from pypdf import PdfReader
    return PdfReader(io.BytesIO(pdf)).metadata


def token_positions(pdf, token) -> list[tuple[int, float, float]]:
    """(page, x, y) of each text run holding ``token`` (PDF user space,
    y up)."""
    from pypdf import PdfReader
    want = _sq(token)
    found = []
    for pno, page in enumerate(PdfReader(io.BytesIO(pdf)).pages):
        def visit(text, cm, tm, _font, _size, pno=pno):
            if want and want in _sq(text or ""):
                x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
                y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                found.append((pno, x, y))
        page.extract_text(visitor_text=visit)
    return found


def page_images(pdf):
    """Every embedded image as a PIL image, in page order."""
    from pypdf import PdfReader
    out = []
    for page in PdfReader(io.BytesIO(pdf)).pages:
        for img in page.images:
            out.append(img.image.convert("RGB"))
    return out


# ── the marks inventory (section 6.3 item 4) ────────────────────────────────

# Structural headings the engines print, squashed and lower-case → label.
_STRUCTURAL = {"tableofcontents": "contents", "contents": "contents", "findingssummary": "findings summary",
               "severitydistribution": "severity distribution", "detailedfindings": "detailed findings",
               "riskoverview": "risk overview", "attackgraph": "attack graph",
               "testcasedetails": "test case details", "artifactdetails": "artifact details"}
# A table's mark strip sits straight above its header row.
_TABLE_HEADS = {"reftitle": "table:findings", "#testcase": "table:testcases", "artifacttype": "table:cleanup"}


def _mark_regex(doc) -> re.Pattern:
    """Inline tokens under the document's profile (IC style), squashed."""
    abbrs = sorted((lvl.get("abbreviation") for lvl in doc.marking._ordered), key=len, reverse=True)
    return re.compile(r"\((?:%s)(?://[^()]*)?\)" % "|".join(re.escape(a) for a in abbrs))


def _labels(doc) -> list[tuple[str, str]]:
    """(squashed lower text, portion label), longest text first."""
    out = [(k, f"heading:{v}") for k, v in _STRUCTURAL.items()]
    out += [(_sq(s.title).lower(), f"section:{s.title.lower()}") for s in doc.sections]
    out += [(_sq(f.title).lower(), f"finding:{f.ref}") for f in doc.findings]
    out += [(_sq(e.description).lower(), f"evidence:{e.description}") for f in doc.findings for e in f.evidence]
    out += [(_sq(t.title).lower(), f"testcase:{t.title}") for t in doc.testcases]
    out += [(_sq(c.title).lower(), f"cleanup:{c.title}") for c in doc.cleanup]
    return sorted(out, key=lambda p: len(p[0]), reverse=True)


def _attribute(after: str, doc, labels) -> str:
    a = after.lower()
    refs = {f.ref.lower(): f.ref for f in doc.findings}
    for head, label in _TABLE_HEADS.items():
        if a.startswith(head) or a.startswith("mark" + head):
            return label
    # An aggregate's strip (the engagement default): the severity chart
    # ("CRITICAL1HIGH1", "1Critical1High") or the risk card ("CriticalCVSS").
    if re.match(r"\d*critical", a):
        return "aggregate"
    # A strip straight above a marked heading: "(S)F01(S)Title",
    # "(C)1(C)Kerberoasting", "(C)1.(C)Implant".
    m = re.match(r"(f\d+|[\d.]+)?\([^()]*\)", a)
    if m:
        if m.group(1) and m.group(1) in refs:
            return f"strip:{refs[m.group(1)]}"
        inner = _attribute(after[m.end():], doc, labels)
        return f"strip:{inner}" if inner != "unattributed" else inner
    # A per-row cell: "(S)F01Title".
    m = re.match(r"(f\d+)", a)
    if m and m.group(1) in refs:
        a = a[m.end():]
    # Evidence: "(S)Figure1.Caption", "(S)Attachment:file(desc)", "Attachment:(S)desc".
    a = re.sub(r"^figure\d+\.", "", a)
    if a.startswith("attachment:") or a.startswith("imagenotavailable:"):
        for text, label in labels:
            if label.startswith("evidence:") and text and text in a[:120]:
                return label
    a = re.sub(r"^[\d.]+(?=[a-z])", "", a)          # a test case or cleanup number
    for text, label in labels:
        if text and a.startswith(text):
            return label
    return "unattributed"


def marks_inventory(pdf, doc) -> list[tuple[str, str, int]]:
    """Every mark token on every page: (portion, mark, page). The portion is
    worked out from the text next to the token; tokens whose neighbours name
    nothing (bottom strips, image overlays) are ``unattributed``."""
    rx, labels = _mark_regex(doc), _labels(doc)
    out = []
    for pno, text in enumerate(pdf_pages_text(pdf), 1):
        s = _sq(text)
        for m in rx.finditer(s):
            portion = _attribute(s[m.end():m.end() + 160], doc, labels)
            out.append((portion, m.group(0), pno))
    return out


def expected_marks(doc) -> Counter:
    """What the content model says must be marked, and at least how often:
    (portion, mark) → minimum count."""
    want = Counter()
    tops = any(a.startswith("TOP") for a in doc.marking.table_anchors)
    for s in doc.sections:
        want[(f"section:{s.title.lower()}", _sq(s.heading_mark.token))] = 1
    want[("heading:contents", _sq(doc.structural_mark.token))] = 1
    if doc.findings:
        want[("heading:findings summary", _sq(doc.structural_mark.token))] = 1
    for f in doc.findings:
        # Contents entry, summary row, detail heading.
        want[(f"finding:{f.ref}", _sq(f.mark.token))] = 3
        if tops:
            want[(f"strip:{f.ref}", _sq(f.mark.token))] = 1
        for e in f.evidence:
            want[(f"evidence:{e.description}", _sq(e.mark.token))] = 1
    for t in doc.testcases:
        want[(f"testcase:{t.title}", _sq(t.mark.token))] = 1
        if tops:                                   # its detail block, marked as a table
            want[(f"strip:testcase:{t.title}", _sq(t.mark.token))] = 1
    for c in doc.cleanup:
        want[(f"cleanup:{c.title}", _sq(c.mark.token))] = 1
        if tops:
            want[(f"strip:cleanup:{c.title}", _sq(c.mark.token))] = 1
    if tops and doc.findings:
        want[("aggregate", _sq(doc.default_mark.token))] = 1
    if tops:
        for label, items in (("table:findings", doc.findings), ("table:testcases", doc.testcases),
                             ("table:cleanup", doc.cleanup)):
            if items:
                want[(label, _sq(doc.table_mark([i.mark for i in items]).token))] = 1
    return want


def _missing(inventory, want: Counter) -> list:
    have = Counter((p, m) for p, m, _ in inventory)
    return sorted((k, n, have.get(k, 0)) for k, n in want.items() if have.get(k, 0) < n)


# Differences between the two engines' inventories (as sets of (portion,
# mark)) that are by design, each with its reason.
ALLOWED_DIFFERENCES = {
    # ReportLab prints the test cases only as detail blocks; the paged engine
    # adds a test case table, which carries its table mark like every table.
    ("paged-only", "table:testcases"): "the paged engine has a test case table; ReportLab has none",
    # Sub-headings only the paged engine prints, marked by the static
    # heading rule like every structural heading.
    ("paged-only", "heading:test case details"): "paged sub-heading above the test case detail blocks",
    ("paged-only", "heading:artifact details"): "paged sub-heading above the cleanup detail blocks",
}


def _inventory_diff(per_row=False) -> list[tuple[str, str, str]]:
    rl = {(p, m) for p, m, _ in marks_inventory(render("reportlab", "inventory", per_row=per_row),
                                                document("reportlab", "inventory", per_row=per_row))}
    pg = {(p, m) for p, m, _ in marks_inventory(render("paged", "inventory", per_row=per_row),
                                                document("paged", "inventory", per_row=per_row))}
    out = [("reportlab-only", p, m) for p, m in sorted(rl - pg)] + [("paged-only", p, m) for p, m in sorted(pg - rl)]
    return [d for d in out if d[1] != "unattributed"]


# ── engine-neutral assertions ported from the older suites ──────────────────

GOLDEN_MARKS = {
    "ic": ("SECRET", {"SQL injection in search": "(S)", "Kerberoastable service account <svc_sql>": "(C)",
                      "Verbose server banner": "(U)"}),
    "tlp": ("TLP:AMBER", {"SQL injection in search": "TLP:AMBER", "Kerberoastable service account <svc_sql>":
                          "TLP:GREEN", "Verbose server banner": "TLP:CLEAR"}),
}


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("scheme", ["ic", "tlp"])
def test_golden_banner_and_portion_marks(engine, scheme):
    """test_report_golden's PDF contract, on both engines."""
    banner, marks = GOLDEN_MARKS[scheme]
    pdf = render(engine, "golden", scheme)
    pp = pages(pdf)
    assert len(pp) >= 3
    for i, text in enumerate(pp, 1):
        assert text.count(banner) >= 2, f"page {i}: banner {banner!r} {text.count(banner)}x"
    for title, mark in marks.items():
        assert re.search(rf"F\d\d\s+{re.escape(mark)}\s+{re.escape(title)}", body(pdf)), (title, mark)
    assert "ACME engaged us for two weeks. <script>alert(1)</script> Key risks" in body(pdf)


@pytest.mark.parametrize("engine", BOTH)
def test_unmarked_report_has_no_banner_or_tokens(engine):
    pdf = render(engine, "golden", "unmarked")
    text = body(pdf)
    assert "SQL injection in search" in text
    assert not re.search(r"\bSECRET\b|UNCLASSIFIED|TLP:|\((U|C|S|TS)\)", text)
    assert not any(re.search(r"\((U|C|S|TS)\)|TLP:", o) for o in outline(pdf))
    assert not re.search(r"SECRET|UNCLASSIFIED|TLP:", metadata(pdf).title or "")


@pytest.mark.parametrize("engine", BOTH)
def test_text_only_layout_leaks_nothing(engine):
    """R7: a text-only layout carries no finding content: not in the text,
    the bookmarks, the metadata, or as an image."""
    secret = "Domain admin via unconstrained delegation"
    f = _finding(secret, "CRITICAL", description="the crown jewels", classification_level="S",
                 evidence=[_evidence(mime_type="image/png", filename="k1", original_filename="shot.png",
                                     description="proof caption")])
    gen = _generator(engine)(engagement=_engagement(default="U"), sections=[_section(SectionType.TEXT, "Intro")],
                             findings=[f], testcases=[], storage=_Storage({"k1": _png()}),
                             marking_profile=_profile())
    out = gen.generate()
    pdf = out.getvalue() if hasattr(out, "getvalue") else out
    text = body(pdf)
    assert "Intro" in text or "INTRO" in text
    assert secret not in text and "crown jewels" not in text and "proof caption" not in text
    # The finding's level does not reach the banner either (the cover's
    # legend lists every level, so look past the cover).
    assert gen.doc.banner.level == "U"
    for i, page in enumerate(pages(pdf)[1:], 2):
        assert page.count("UNCLASSIFIED") >= 2 and "SECRET" not in page, f"page {i}"
    assert not any(secret in o for o in outline(pdf))
    md = metadata(pdf)
    for value in (md.title, md.subject, md.get("/Keywords")):
        assert secret not in (value or "")
    assert b"/Subtype /Image" not in pdf


@pytest.mark.parametrize("engine", BOTH)
def test_hostile_title_and_suffix_print_as_text(engine):
    title = '<b>bold?</b> "; } @import url(http://127.0.0.1:9/x.css); <img src=x>'
    suffix = '//"x" </span><a href="http://127.0.0.1:9">'
    f = _finding(title, "HIGH", classification_level="S", classification_suffix=suffix)
    gen = _generator(engine)(engagement=_engagement(default="U"), sections=_findings_section(), findings=[f],
                             testcases=[], marking_profile=_profile(table_mark_anchors=["TOP_LEFT"]))
    out = gen.generate()
    pdf = out.getvalue() if hasattr(out, "getvalue") else out
    token = f"(S{suffix})"
    assert "<b>bold?</b>" in body(pdf)
    assert "@import url(http://127.0.0.1:9/x.css)" in body(pdf)
    # The suffix is part of the mark, printed as text, in front of the title.
    assert re.search(r"F01" + re.escape(_sq(token)) + re.escape(_sq("<b>bold?</b>")), _sq(body(pdf)))
    assert any(_sq(token) in _sq(o) for o in outline(pdf))


# ── section 6.1, one test per row ───────────────────────────────────────────

@pytest.mark.parametrize("engine", BOTH)
def test_row01_banner_top_and_bottom_of_every_page(engine):
    pdf = render(engine, "golden", "ic")
    for i, text in enumerate(pages(pdf), 1):
        assert text.count("SECRET") >= 2, f"page {i} (the cover is page 1)"


@pytest.mark.parametrize("engine", BOTH)
def test_row02_tlp_banner_on_every_page(engine):
    pdf = render(engine, "golden", "tlp")
    for i, text in enumerate(pages(pdf), 1):
        assert text.count("TLP:AMBER") >= 2, f"page {i}"
    # IC-style parenthetical tokens never appear under TLP.
    assert not re.search(r"\((U|C|S|TS)\)", body(pdf))


@pytest.mark.parametrize("engine", BOTH)
def test_row03_banner_is_the_highest_mark_in_the_document(engine):
    pdf = render(engine, "rollup")
    assert document(engine, "rollup").banner.level == "TS"
    for i, text in enumerate(pages(pdf), 1):
        assert text.count("TOP SECRET") >= 2, f"page {i}"


@pytest.mark.parametrize("engine", BOTH)
def test_row04_cover_footer_label_suppressed_when_marked(engine):
    marked, unmarked = render(engine, "cover", True), render(engine, "cover", False)
    assert "PROPRIETARY-LABEL" in pages(unmarked)[0], "control: the label prints on an unmarked cover"
    assert "PROPRIETARY-LABEL" not in body(marked)


@pytest.mark.parametrize("engine", BOTH)
def test_row05_cover_legend(engine):
    pdf = render(engine, "golden", "ic")
    cover = _sq(pages(pdf)[0])
    assert "CLASSIFICATIONLEGEND" in cover.upper()
    for name in ("UNCLASSIFIED", "CONFIDENTIAL", "SECRET", "TOPSECRET"):
        assert name in cover, name
    assert _sq("Distribution limited to the client.") in cover
    # No legend without a banner: the unmarked cover has none.
    assert "CLASSIFICATIONLEGEND" not in _sq(pages(render(engine, "golden", "unmarked"))[0]).upper()


@pytest.mark.parametrize("engine", engines(reportlab=False))
def test_row05_long_distribution_statement_wraps_whole(engine):
    """The paged engine wraps the statement instead of cutting it at three
    lines of 95 characters, as ReportLab's cover does (``_draw_cover_marking``,
    a known ReportLab limit, by design not repeated)."""
    statement = " ".join(f"clause{i:02d}" for i in range(60)) + " END-OF-STATEMENT."
    pdf = render(engine, "cover", True, statement)
    assert _sq(statement) in _sq(pages(pdf)[0])


@pytest.mark.parametrize("engine", BOTH)
def test_row06_section_heading_carries_own_mark_else_structural(engine):
    pdf = render(engine, "golden", "ic")
    assert has(pdf, r"\(S\)ExecutiveSummary", re.I)        # explicitly marked S
    assert has(pdf, r"\(U\)Findings", re.I)                # unmarked: the structural mark
    assert has(pdf, r"\(U\)Appendix", re.I)
    assert not has(pdf, r"\(C\)ExecutiveSummary", re.I)


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("mode, mark", [("LOWEST", "(U)"), ("INHERIT", "(C)")])
def test_row07_static_heading_rule(engine, mode, mark):
    """Structural headings take the lowest level, or the engagement default
    (C here) under INHERIT: the contents, sub-headings, unmarked sections."""
    pdf = render(engine, "headings", mode)
    m = re.escape(mark)
    assert has(pdf, m + r"(TABLEOF)?CONTENTS", re.I)
    assert has(pdf, m + r"FindingsSummary", re.I)
    assert has(pdf, m + r"Overview", re.I)
    assert has(pdf, m + r"Findings(?!Summary)", re.I)
    other = "(C)" if mark == "(U)" else "(U)"
    assert not has(pdf, re.escape(other) + r"(TABLEOF)?CONTENTS|" + re.escape(other) + "FindingsSummary", re.I)


@pytest.mark.parametrize("engine", BOTH)
def test_row08_contents_and_bookmarks_carry_marks(engine):
    pdf = render(engine, "golden", "ic")
    toc = next(_sq(p) for p in pages(pdf) if re.search(r"CONTENTS", p, re.I) and "F01" in p)
    for ref, mark, title in (("F01", "(S)", "SQL injection in search"), ("F05", "(U)", "Verbose server banner")):
        assert _sq(f"{ref}{mark}{title}") in toc, (ref, title)
    assert re.search(r"\(S\)ExecutiveSummary", toc, re.I)
    assert re.search(r"\(U\)Findings", toc, re.I)
    bms = [o.lower() for o in outline(pdf)]
    for entry in ("F01 (S) SQL injection in search", "F02 (C) Kerberoastable service account <svc_sql>",
                  "F05 (U) Verbose server banner", "(S) Executive Summary", "(U) Findings", "(U) Test Cases"):
        assert entry.lower() in bms, (entry, bms)


@pytest.mark.parametrize("engine", BOTH)
def test_row09_finding_title_prefixed_with_its_mark(engine):
    pdf = render(engine, "golden", "ic")
    # Contents entry, summary row and the finding's own heading.
    for ref_mark_title in ("(S)SQLinjectioninsearch", "(C)SMBsigningnotrequired", "(U)Verboseserverbanner"):
        n = len(re.findall(r"F\d\d" + re.escape(ref_mark_title), _sq(body(pdf))))
        assert n >= 3, (ref_mark_title, n)


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("anchors, strips", [(("TOP_LEFT", "BOTTOM_RIGHT"), 2), (("CAPTION", "BOTTOM_RIGHT"), 1),
                                             (("TOP_CENTER",), 1)])
def test_row10_finding_card_mark_strips(engine, anchors, strips):
    """A strip per distinct anchor around each finding, CAPTION meaning
    bottom right. Alpha (C//ALPHA) is never the table's mark, so every extra
    token is one of its card strips."""
    plain = count(render(engine, "cards"), "(C//ALPHA)")
    assert plain >= 3                                     # contents, summary, heading
    assert count(render(engine, "cards", anchors), "(C//ALPHA)") - plain == strips
    if any(a.startswith("TOP") for a in anchors):
        # The top strip comes before the card's heading.
        assert has(render(engine, "cards", anchors), re.escape("(C//ALPHA)F01(C//ALPHA)Alphafinding"))


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("anchor", ["TOP_RIGHT", "TOP_LEFT"])
def test_row11_table_carries_its_highest_mark_with_suffix(engine, anchor):
    pdf = render(engine, "cards", (anchor,))
    assert has(pdf, r"FindingsSummary" + re.escape("(S//BRAVO)") + r"REFTITLE", re.I), _sq(body(pdf))[:600]
    assert not has(pdf, r"FindingsSummary" + re.escape("(C//ALPHA)"), re.I)


@pytest.mark.parametrize("engine", BOTH)
def test_row12_per_row_marks(engine):
    off = _sq(next(p for p in pages(render(engine, "cards")) if re.search("Findings Summary", p, re.I)))
    assert re.search(r"F01" + re.escape("(C//ALPHA)") + "Alphafinding", off)
    assert re.search(r"F02" + re.escape("(S//BRAVO)") + "Bravofinding", off)
    assert "MARKREFTITLE" not in off
    on = _sq(next(p for p in pages(render(engine, "cards", per_row=True)) if re.search("Findings Summary", p, re.I)))
    assert "MARKREFTITLE" in on
    assert re.search(re.escape("(C//ALPHA)") + r"F01Alphafinding", on)
    assert re.search(re.escape("(S//BRAVO)") + r"F02Bravofinding", on)


@pytest.mark.parametrize("engine", BOTH)
def test_row13_aggregates_carry_the_engagement_default(engine):
    """Every portion is marked S or U; only an aggregate can print the
    engagement default (C//AGG)."""
    assert count(render(engine, "aggregate", ()), "(C//AGG)") == 0
    assert count(render(engine, "aggregate"), "(C//AGG)") >= 1


@pytest.mark.parametrize("engine", BOTH)
def test_row14_caption_anchor_starts_the_caption_with_the_mark(engine):
    pdf = render(engine, "evidence", ("CAPTION",))
    assert has(pdf, re.escape("(S//EV)") + r"(Figure\d+\.)?Firstcapture")
    assert count(pdf, "(S//EV)") == 1


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("anchors, lines", [(("TOP_LEFT", "BOTTOM_CENTER"), 2), (("BOTTOM_RIGHT",), 1),
                                            (("TOP_LEFT", "TOP_LEFT"), 1)])
def test_row15_image_anchors_outside_the_image(engine, anchors, lines):
    assert count(render(engine, "evidence", ()), "(S//EV)") == 0
    pdf = render(engine, "evidence", anchors)
    assert count(pdf, "(S//EV)") == lines
    if "TOP_LEFT" in anchors:
        # Above the figure: before the caption, nothing of the image between.
        at = _sq(body(pdf)).index(_sq("(S//EV)"))
        assert _sq(body(pdf)).index("Firstcapture") > at


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("anchors", [("TOP_RIGHT",), ("CAPTION",)])
def test_row16_stamped_images_label_over_the_picture(engine, anchors):
    """stamp_images: one more mark, drawn over the picture (CAPTION only:
    the top-left corner)."""
    off = count(render(engine, "evidence", anchors, False), "(S//EV)")
    on = count(render(engine, "evidence", anchors, True), "(S//EV)")
    assert on - off == 1, (off, on)


def _changed(img, box) -> int:
    """Pixels inside ``box`` (fractions l, t, r, b) not the source colour."""
    w, h = img.size
    l, t, r, b = int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h)
    px = img.load()
    return sum(1 for x in range(l, r) for y in range(t, b)
               if max(abs(c - s) for c, s in zip(px[x, y], SOURCE_COLOR)) > 24)


_QUADRANT = {"TOP_LEFT": (0, 0, .5, .5), "TOP_RIGHT": (.5, 0, 1, .5), "BOTTOM_LEFT": (0, .5, .5, 1),
             "BOTTOM_RIGHT": (.5, .5, 1, 1)}
_OPPOSITE = {"TOP_LEFT": "BOTTOM_RIGHT", "TOP_RIGHT": "BOTTOM_LEFT"}


@pytest.mark.parametrize("engine", engines(reportlab=False))
@pytest.mark.parametrize("source, anchors, corner", [("evidence", ("TOP_RIGHT",), "TOP_RIGHT"),
                                                     ("evidence", ("CAPTION",), "TOP_LEFT"),
                                                     ("markdown", ("TOP_RIGHT",), "TOP_RIGHT")])
def test_row16_stamped_mark_burned_into_the_bitmap(engine, source, anchors, corner):
    """Decision 8: the paged engine also burns the stamp into the picture,
    so it survives extracting the image from the PDF. ReportLab draws text
    over the image only (its embedded bitmap is the source), so this row is
    paged-only. Compared against the unstamped source: the image is solid
    blue, the stamp's white pad and text are not."""
    pdf = render(engine, source, anchors, True)
    imgs = [im for im in page_images(pdf) if im.size[0] >= 100]
    assert imgs, "no image embedded"
    img = imgs[0]
    assert _changed(img, _QUADRANT[corner]) > 30, "no stamp at the anchor"
    assert _changed(img, _QUADRANT[_OPPOSITE[corner]]) == 0, "the rest of the picture changed"
    # Without stamp_images the bitmap is the source.
    plain = [im for im in page_images(render(engine, source, anchors, False)) if im.size[0] >= 100][0]
    assert _changed(plain, (0, 0, 1, 1)) == 0


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("kind", ["file", "broken"])
@pytest.mark.parametrize("anchors", [(), ("CAPTION",), ("TOP_LEFT",)])
def test_row17_non_image_evidence_line_carries_the_mark(engine, kind, anchors):
    pdf = render(engine, "evidence", anchors, False, kind)
    tok = re.escape("(S//EV)")
    assert has(pdf, tok + r"(Attachment|Imagenotavailable):|Attachment:" + tok), _sq(body(pdf))[-300:]
    assert count(pdf, "(S//EV)") == 1


@pytest.mark.parametrize("engine", BOTH)
def test_row18_markdown_image_inherits_and_is_stamped(engine):
    """An app image in markdown carries its portion's mark (S//MD) even with
    a caption-only profile and stamp_images off."""
    without = count(render(engine, "markdown", ("CAPTION",), False, False), "(S//MD)")
    with_img = count(render(engine, "markdown", ("CAPTION",), False, True), "(S//MD)")
    assert with_img - without == 1, (without, with_img)


@pytest.mark.parametrize("engine", BOTH)
def test_row18_caption_only_falls_back_to_the_top_left(engine):
    """No caption to carry the mark: it goes to the top-left corner; compared
    with the same image under BOTTOM_RIGHT."""
    def stamp_pos(anchors):
        pdf = render(engine, "markdown", anchors, False, True)
        ref = render(engine, "markdown", anchors, False, False)
        pos = token_positions(pdf, "(S//MD)")
        assert len(pos) == len(token_positions(ref, "(S//MD)")) + 1
        return max(pos, key=lambda p: (p[0], -p[2]))    # the one lowest on the latest page: the image's
    _p1, x_tl, y_tl = stamp_pos(("CAPTION",))
    _p2, x_br, y_br = stamp_pos(("BOTTOM_RIGHT",))
    assert x_tl < x_br and y_tl > y_br, ((x_tl, y_tl), (x_br, y_br))


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("per_row", [False, True])
def test_row19_test_case_title_carries_its_mark(engine, per_row):
    pdf = render(engine, "testcases", per_row=per_row)
    for tok, title in (("(C//TCA)", "Alphaprobe"), ("(S//TCB)", "Bravoprobe")):
        assert has(pdf, re.escape(tok) + r"([\d.]+)?" + title), (tok, _sq(body(pdf))[:800])


@pytest.mark.parametrize("engine", BOTH)
def test_row19_test_case_detail_block_marked_as_a_table(engine):
    """Each test case's detail block gets strips at the table anchors. Alpha
    (C//TCA) is never a table's highest mark, so its extra token is its own
    block's strip."""
    off = count(render(engine, "testcases"), "(C//TCA)")
    on = count(render(engine, "testcases", ("TOP_LEFT",)), "(C//TCA)")
    assert on - off >= 1, (off, on)
    assert has(render(engine, "testcases", ("TOP_LEFT",)), re.escape("(C//TCA)") + r"[\d.]+" + re.escape("(C//TCA)")
               + "Alphaprobe")


@pytest.mark.parametrize("engine", BOTH)
def test_row20_cleanup_table_rows_marked_in_the_title_cell(engine):
    """Without per-row marks the mark prefixes the title cell, as in the
    findings summary (``_row_mark_cell`` / title prefix). The table row reads
    "<title> File Pending"; a detail block reads "TYPE File"."""
    pdf = render(engine, "cleanup")
    assert has(pdf, re.escape("(C//CLA)") + r"AlphaimplantFilePending"), _sq(body(pdf))[:700]
    assert has(pdf, re.escape("(S//CLB)") + r"BravoimplantFilePending")


@pytest.mark.parametrize("engine", BOTH)
def test_row20_cleanup_per_row_mark_column(engine):
    pdf = render(engine, "cleanup", per_row=True)
    assert has(pdf, r"MARKARTIFACT")
    assert has(pdf, re.escape("(C//CLA)") + r"AlphaimplantFilePending")


@pytest.mark.parametrize("engine", BOTH)
def test_row20_cleanup_table_strips(engine):
    pdf = render(engine, "cleanup", ("TOP_LEFT",))
    assert has(pdf, re.escape("(S//CLB)") + r"ARTIFACT")


@pytest.mark.parametrize("engine", BOTH)
def test_row20_cleanup_detail_headers_marked(engine):
    pdf = render(engine, "cleanup")
    assert has(pdf, r"\d+\.?" + re.escape("(C//CLA)") + r"Alphaimplant(?!File)")
    assert has(pdf, r"\d+\.?" + re.escape("(S//CLB)") + r"Bravoimplant(?!File)")


@pytest.mark.parametrize("engine", BOTH)
def test_row21_evidence_inherits_its_findings_mark(engine):
    pdf = render(engine, "inherit")
    s = _sq(body(pdf))
    inh, own = re.escape("(S//INH)"), re.escape("(C)")
    assert re.search(inh + r"Attachment:[^()]*\(?inheritedproof|Attachment:" + inh + "inheritedproof", s), s[-400:]
    assert re.search(own + r"Attachment:[^()]*\(?ownproof|Attachment:" + own + "ownproof", s), s[-400:]


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("scheme, banner", [("ic", "SECRET"), ("tlp", "TLP:AMBER"), ("unmarked", None)])
def test_row22_pdf_title_starts_with_the_banner(engine, scheme, banner):
    title = metadata(render(engine, "golden", scheme)).title
    if banner:
        assert title.startswith(banner + " — "), title
    else:
        assert title.startswith("Op Nightfall — "), title


# Row 23: the lint runs in the route before either engine is chosen.

async def _blocking_setup(db, enforcement):
    from models.finding import Severity
    from models.marking_profile import MarkingEnforcement, MarkingProfile, MarkingScheme
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement, _make_finding
    from tests.report_factories import _LEVELS
    profile = MarkingProfile(id=str(uuid.uuid4()), name="IC", scheme=MarkingScheme.IC_DOD, levels=_LEVELS,
                             enforcement=getattr(MarkingEnforcement, enforcement))
    db.add(profile)
    await db.flush()
    eng = await _make_engagement(db, name="Lint", client_name="Acme", marking_profile_id=profile.id)
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Main")
    db.add(layout)
    await db.flush()
    db.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.FINDINGS,
                         title="Findings", sort_order=0, classification_level="U"))
    await _make_finding(db, eng, title="Unmarked one", severity=Severity.HIGH, status="OPEN")
    await db.flush()
    return eng.id, layout.id


@pytest.mark.parametrize("engine", ["reportlab", "weasyprint"])
async def test_row23_lint_blocks_before_either_engine(engine, client, db_session, make_user, authenticate_as,
                                                     monkeypatch):
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    admin = await make_user(role="admin")
    eng_id, layout_id = await _blocking_setup(db_session, "BLOCK")
    authenticate_as(admin)
    r = await client.post("/reports/generate", json={"engagement_id": eng_id, "layout_id": layout_id,
                                                     "report_format": "pdf", "pdf_engine": engine})
    assert r.status_code == 400, r.text
    assert "Marking enforcement is set to BLOCK" in r.json()["detail"] and "Unmarked one" in r.json()["detail"]


@pytest.mark.parametrize("engine", ["reportlab", "weasyprint"])
async def test_row23_lint_warns_for_either_engine(engine, client, db_session, make_user, authenticate_as,
                                                  monkeypatch):
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    admin = await make_user(role="admin")
    eng_id, layout_id = await _blocking_setup(db_session, "WARN")
    authenticate_as(admin)
    r = await client.post("/reports/generate", json={"engagement_id": eng_id, "layout_id": layout_id,
                                                     "report_format": "pdf", "pdf_engine": engine})
    assert r.status_code == 200, r.text
    assert r.headers["x-report-engine"] == engine
    assert r.headers["x-marking-warnings"] == "1"


# ── the marks inventory ─────────────────────────────────────────────────────

def test_scenarios_leave_the_shared_golden_profiles_alone():
    from tests.report_factories import GOLDEN_PROFILES
    before = {k: dict(vars(p)) for k, p in GOLDEN_PROFILES.items() if p is not None}
    SCENARIOS["inventory"](True)
    SCENARIOS["golden"]("ic", table_mark_anchors=["TOP_LEFT"])
    assert before == {k: dict(vars(p)) for k, p in GOLDEN_PROFILES.items() if p is not None}


@pytest.mark.parametrize("engine", BOTH)
def test_inventory_helper_reads_every_token(engine):
    """Sanity for the helper: every token on the page is collected, and
    almost all are attributed to a portion."""
    pdf, doc = render(engine, "inventory"), document(engine, "inventory")
    inv = marks_inventory(pdf, doc)
    assert len(inv) == len(_mark_regex(doc).findall(_sq(" ".join(pages(pdf)))))
    assert sum(1 for p, _, _ in inv if p != "unattributed") >= 0.6 * len(inv), Counter(p for p, _, _ in inv)


@pytest.mark.parametrize("engine", BOTH)
@pytest.mark.parametrize("per_row", [False, True])
def test_inventory_holds_everything_the_content_model_marks(engine, per_row):
    """Each section heading, finding (contents, summary row, heading, card
    strip), evidence item, test case and cleanup item (and their detail
    blocks' strips), table and aggregate is marked with its effective mark,
    at least as often as the model says."""
    pdf, doc = render(engine, "inventory", per_row=per_row), document(engine, "inventory", per_row=per_row)
    want = expected_marks(doc)
    if engine == "reportlab":
        # ReportLab has no test case table (ALLOWED_DIFFERENCES).
        want.pop(("table:testcases", _sq(doc.table_mark([t.mark for t in doc.testcases]).token)), None)
    missing = _missing(marks_inventory(pdf, doc), want)
    assert not missing, "\n".join(f"{k}: want {n}, found {h}" for k, n, h in missing)


@pytest.mark.parametrize("per_row", [False, True])
def test_inventory_reportlab_vs_paged_differences_are_allowed(per_row):
    """Every difference between the two engines' inventories (as sets of
    portion and mark) is listed in ALLOWED_DIFFERENCES with its reason."""
    diff = _inventory_diff(per_row)
    unknown = [d for d in diff if d[:2] not in ALLOWED_DIFFERENCES]
    assert not unknown, "unexplained differences:\n" + "\n".join(map(str, unknown))


# ── golden text per page (paged engine) ─────────────────────────────────────

@pytest.fixture
def frozen_clock(monkeypatch):
    import utils.reports.content as content
    import utils.timeutil as timeutil
    import version
    monkeypatch.setattr(content, "utcnow", lambda: GOLDEN_FIXED_NOW)
    monkeypatch.setattr(timeutil, "utcnow", lambda: GOLDEN_FIXED_NOW)
    monkeypatch.setattr(version, "VERSION", "0.0.0-golden")


def _paged_golden_text(pdf: bytes) -> str:
    return "".join(f"=== page {i} ===\n{text}\n" for i, text in enumerate(pdf_pages_text(pdf), 1))


@pytest.mark.parametrize("scheme", ["ic", "tlp", "unmarked"])
def test_paged_text_per_page_matches_golden(scheme, frozen_clock):
    """Any change to a mark, an order or a wording in the paged output shows
    as a diff. Regenerate with UPDATE_GOLDEN=1 and review it."""
    from utils.reports.paged import PagedReportGenerator
    text = _paged_golden_text(PagedReportGenerator(**golden_report(scheme)).generate())
    assert "November 28, 2026" in text, "the clock is frozen"
    path = GOLDEN / f"paged_{scheme}.txt"
    if UPDATE or not path.exists():
        path.write_text(text, encoding="utf-8")
        if not UPDATE:
            pytest.fail(f"wrote missing golden {path.name}; review it and re-run")
        return
    assert text == path.read_text(encoding="utf-8"), (
        f"{path.name} differs; if intended, regenerate with UPDATE_GOLDEN=1 and review the diff")
