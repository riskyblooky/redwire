"""The new PDF engine writes a tagged PDF (docs/report-engine-weasyprint.md
7.5, milestone M12): what a validator cannot check, and what must not
regress before veraPDF (CI job ``pdf-ua``) sees the file.

- Every file is tagged: structure tree, language, title shown in the title
  bar, XMP metadata with the PDF/UA-1 identification.
- Every image has a meaningful text alternative, per kind: evidence (its
  description, else "Screenshot: <file name>", else the figure number when
  the theme hides file names), markdown images (the author's alt text, else
  the file's name, else the figure number), the theme logo, and every SVG
  chart (a summary of its numbers). Decoration (the cover photo, the draft
  watermark, rules and bars) is drawn as backgrounds: artifacts, no figure.
- Tables: every header cell has a scope (templates and markdown tables),
  and every data cell in a table with headers is linked to its headers.
- Headings run in order: the first is H1 and none skips a level, also
  where authors write their own (``view.relevel_headings``).
- Links hold text only, so every link annotation sits in a Link element.
- No ``opacity`` in the paged stylesheets, templates or charts (a
  transparency group leaves text untagged, PDF/UA 7.1-3).
- A character no bundled font has is reported (``result['missing_glyphs']``)
  and fails the golden fixtures.
- A password keeps the accessibility and extraction permissions and the
  structure tree.

The fixtures (``tests/ua_fixtures.py``) are the ones CI hands to veraPDF.
"""
from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import ua_fixtures as F

PAGED = Path(__file__).resolve().parent.parent / "utils" / "reports" / "paged"


# ── rendering (cached: each fixture renders once per run) ──────────────────

@lru_cache(maxsize=None)
def _render(name: str, password: str | None = None, draft: bool = False):
    gen = F.generator(name, pdf_password=password, draft=draft)
    pdf = gen.generate()
    return pdf, dict(gen.result)


def pdf_of(name, **kw) -> bytes:
    return _render(name, **kw)[0]


def result_of(name, **kw) -> dict:
    return _render(name, **kw)[1]


# ── reading the structure tree ──────────────────────────────────────────────

def _reader(pdf: bytes, password: str | None = None):
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(pdf))
    if r.is_encrypted:
        assert r.decrypt(password or "")
    return r


def elements(pdf: bytes, password: str | None = None) -> list[dict]:
    """Every structure element in document order: S (type), Alt, A
    (attributes, merged), ID, depth."""
    from pypdf.generic import ArrayObject, DictionaryObject
    r = _reader(pdf, password)
    out: list[dict] = []

    def attrs(el) -> dict:
        a = el.get("/A")
        if a is None:
            return {}
        a = a.get_object()
        items = a if isinstance(a, ArrayObject) else [a]
        merged: dict = {}
        for it in items:
            it = it.get_object()
            if isinstance(it, DictionaryObject):
                merged.update({k: v for k, v in it.items()})
        return merged

    def walk(node, depth):
        node = node.get_object()
        if not isinstance(node, DictionaryObject) or "/S" not in node:
            return
        out.append({"S": str(node["/S"]), "Alt": node.get("/Alt"), "A": attrs(node),
                    "ID": node.get("/ID"), "depth": depth, "el": node})
        k = node.get("/K")
        if k is None:
            return
        k = k.get_object()
        for child in (k if isinstance(k, ArrayObject) else [k]):
            walk(child, depth + 1)

    root = r.trailer["/Root"]["/StructTreeRoot"].get_object()
    k = root["/K"].get_object()
    for top in (k if isinstance(k, ArrayObject) else [k]):
        walk(top, 0)
    return out


def figures(pdf, password=None) -> list[str]:
    return [str(e["Alt"]) if e["Alt"] is not None else None for e in elements(pdf, password) if e["S"] == "/Figure"]


def headings(pdf) -> list[int]:
    return [int(e["S"][2]) for e in elements(pdf) if re.fullmatch(r"/H[1-6]", e["S"])]


FIXTURES = sorted(F.FIXTURES)


# ── the file is tagged ──────────────────────────────────────────────────────

@pytest.mark.parametrize("name", FIXTURES)
def test_every_fixture_is_a_tagged_pdf_with_language_title_and_ua_metadata(name):
    r = _reader(pdf_of(name))
    cat = r.trailer["/Root"]
    assert "/StructTreeRoot" in cat
    assert cat["/MarkInfo"]["/Marked"] in (True, "true")
    assert str(cat["/Lang"]) == "en"
    assert cat["/ViewerPreferences"]["/DisplayDocTitle"] in (True, "true")
    xmp = cat["/Metadata"].get_object().get_data().decode("utf-8", "replace")
    assert "pdfuaid:part" in xmp and re.search(r"pdfuaid:part[^0-9]{1,40}1", xmp)
    assert r.metadata.title and "<dc:title>" in xmp
    for page in r.pages:
        assert page.get("/Tabs") == "/S"


@pytest.mark.parametrize("name", FIXTURES)
def test_weasyprint_reports_no_missing_glyph_and_no_image_without_alt(name):
    res = result_of(name)
    assert res["missing_glyphs"] == [], f"{name}: no bundled font has {res['missing_glyphs']}"
    assert res["images_without_alt"] == []


def test_a_missing_glyph_is_detected():
    """The check above can fail: a character no bundled font has (Linear B,
    U+10000) comes back in the result, from WeasyPrint's .notdef warning."""
    kw = F.golden("unmarked")
    kw["sections"][0].content = "A character nobody ships: \U00010000."
    from utils.reports.paged import PagedReportGenerator
    gen = PagedReportGenerator(**kw)
    gen.generate()
    assert gen.result["missing_glyphs"] == ["U+10000"]


# ── alternative text, per image kind ────────────────────────────────────────

def test_every_figure_has_alt_text_in_every_fixture():
    for name in FIXTURES:
        alts = figures(pdf_of(name))
        assert all(a and a.strip() for a in alts), (name, alts)


def test_alt_text_per_image_kind():
    alts = figures(pdf_of("all-blocks"))
    want = [
        # The theme logo (cover; the running head's copy is page furniture).
        "Issuer's logo",
        # Markdown images: the author's alt text, else the file's name.
        "Network diagram of the estate",
        "The error page with the SQL syntax error",
        "Image: error-dialog.png",
        # Evidence: its description, else "Screenshot: <file name>".
        "The search page returning the users table",
        "Screenshot: error-page.png",
        # Test case evidence, the same rules.
        "Roasted ticket",
        "Screenshot: hashcat.png",
    ]
    for w in want:
        assert w in alts, (w, alts)
    # The charts: a summary of what each shows, with its numbers.
    charts = {
        "risk overview donut": r"^5 findings: Critical 1, High 1, Medium 1, Low 1, Info 1\.$",
        "exposure by asset": r"^Exposure by asset: dc01 3; web01 3",
        "severity bar": r"^Findings by severity: Critical 1, High 1, Medium 1, Low 1, Info 1\.$",
        # The attack narrative's attack path, step by step.
        "attack narrative": (r"^Attack path: start: T\d Phish the helpdesk \(Dec 1, 09:05, not detected\); "
                             r"then F01 SQL injection in search; then F02 Kerberoastable service account; "
                             r"then objective: T\d Domain admin \(Dec 3, 10:00, partially detected\)\.$"),
        "attack path": r"^Attack path for F01: 2 test cases, 2 findings; 3 links\.$",
        "fix priorities": (r"^Attack paths, findings to fix highlighted: start: T\d Phish the helpdesk; then F01 "
                           r"SQL injection in search; then F02 Kerberoastable service account; then objective: "
                           r"T\d Domain admin\.$"),
    }
    for kind, pattern in charts.items():
        assert any(re.match(pattern, a) for a in alts), (kind, alts)


def test_alt_text_without_file_names_falls_back_to_the_figure_number():
    """A theme that hides evidence file names hides them from the text
    alternative too."""
    kw = F.all_blocks(False)
    kw["theme"] = F.theme(show_evidence_filenames=False)
    from utils.reports.paged import PagedReportGenerator
    gen = PagedReportGenerator(**kw)
    alts = figures(gen.generate())
    assert not any("error-page.png" in a or "error-dialog.png" in a or "hashcat.png" in a for a in alts), alts
    assert any(re.fullmatch(r"Screenshot, figure \d+", a) for a in alts), alts
    assert any(re.fullmatch(r"Image, figure \d+", a) for a in alts), alts
    assert gen.result["images_without_alt"] == []


def test_decoration_is_not_a_figure():
    """The cover photo and the draft watermark are backgrounds (artifacts):
    no figure without alt text, none with a made-up one."""
    gen = F.generator("cover-photo", draft=True)
    pdf = gen.generate()
    # The same figures (the charts) as without the photo and the watermark.
    assert figures(pdf) == figures(pdf_of("golden-unmarked"))
    assert gen.result["images_without_alt"] == [] and "cover-bg" not in gen.result["dropped"]


def test_paged_templates_never_leave_an_image_without_alt():
    for path in (PAGED / "templates").rglob("*.j2"):
        for tag in re.findall(r"<img\b[^>]*>", path.read_text(encoding="utf-8")):
            assert re.search(r'\balt="[^"]+"', tag), (path.name, tag)


# ── markdown in the PDF ─────────────────────────────────────────────────────

def test_relevel_headings_continues_the_outline():
    from utils.reports.paged.view import relevel_headings
    # Under a chapter (H1): the author's shallowest heading becomes H2.
    assert relevel_headings("<h3>a</h3><p>x</p><h4>b</h4><h3>c</h3>", 1) == \
        "<h2>a</h2><p>x</p><h3>b</h3><h2>c</h2>"
    # A skip in the author's own levels is closed up.
    assert relevel_headings("<h1>a</h1><h4>b</h4>", 1) == "<h2>a</h2><h3>b</h3>"
    # Under a finding (H2); with no heading above (0) it starts at H1.
    assert relevel_headings("<h1>a</h1>", 2) == "<h3>a</h3>"
    assert relevel_headings("<h2>a</h2><h3>b</h3>", 0) == "<h1>a</h1><h2>b</h2>"
    # Never past H6.
    assert relevel_headings("<h1>a</h1><h2>b</h2><h3>c</h3>", 5) == "<h6>a</h6><h6>b</h6><h6>c</h6>"
    assert relevel_headings("<p>no headings</p>", 1) == "<p>no headings</p>"


def test_links_hold_text_and_markdown_header_cells_get_a_scope():
    from utils.reports.paged.view import scope_header_cells, text_only_links
    assert text_only_links('<a href="https://x.test"><code>a</code> <strong>b</strong></a>') == \
        '<a href="https://x.test">a b</a>'
    assert text_only_links('<a href="https://x.test"><img src="rw-asset:md-1" alt="Logo" /></a>') == \
        '<a href="https://x.test">Logo</a>'
    assert scope_header_cells('<thead><tr><th>A</th><th style="text-align: right;">B</th></tr></thead>'
                              '<tbody><tr><td>1</td><td>2</td></tr></tbody>') == \
        ('<thead><tr><th scope="col">A</th><th scope="col" style="text-align: right;">B</th></tr></thead>'
         '<tbody><tr><td>1</td><td>2</td></tr></tbody>')


def test_rich_text_in_the_pdf_scopes_relevels_and_flattens():
    from utils.reports.paged.view import _Figures, _Marks, _Rich
    rich = _Rich({}, {}, _Figures({}, _Marks(), page_size="letter", stamp_burn=False), [])
    html = str(rich("### Steps\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n[**the** `docs`](https://x.test)", level=2))
    assert "<h3>Steps</h3>" in html and '<th scope="col">A</th>' in html
    assert re.search(r'<a href="https://x.test"[^>]*>the docs</a>', html)


def test_a_file_name_as_alt_text_is_said_as_one():
    """The editor writes a pasted file's name as its alt text: the PDF says
    "Image: <name>" rather than reading the name as a description."""
    from utils.reports.paged.view import _Figures, _Marks, _Rich
    md_id = "5d0c2f4e-8a7b-4c33-9f00-0000000000b1"
    rich = _Rich({md_id: "md-1"}, {"md-1": "/nonexistent.png"},
                 _Figures({}, _Marks(), page_size="letter", stamp_burn=False), [])
    html = str(rich(f"![IMG_0042.PNG](/api/markdown-images/{md_id})"))
    assert 'alt="Image: IMG_0042.PNG"' in html
    html = str(rich(f"![The login page](/api/markdown-images/{md_id})"))
    assert 'alt="The login page"' in html
    html = str(rich(f"![image](/api/markdown-images/{md_id})"))
    assert re.search(r'alt="Image, figure \d+"', html)


# ── tables and headings in the files ───────────────────────────────────────

def test_paged_templates_scope_every_header_cell():
    for path in (PAGED / "templates").rglob("*.j2"):
        for tag in re.findall(r"<th\b[^>]*>", path.read_text(encoding="utf-8")):
            assert re.search(r'\bscope="(col|row)"', tag), (path.name, tag)


@pytest.mark.parametrize("name", FIXTURES)
def test_data_cells_are_linked_to_their_headers(name):
    """In every table that has header cells, every header has an ID and every
    data cell names its headers (WeasyPrint's tagger, from scope)."""
    els = elements(pdf_of(name))
    tables, current = [], None
    for e in els:
        if e["S"] == "/Table":
            current = {"depth": e["depth"], "th": [], "td": []}
            tables.append(current)
        elif current is not None and e["depth"] <= current["depth"]:
            current = None
        if current is not None and e["S"] in ("/TH", "/TD"):
            current["th" if e["S"] == "/TH" else "td"].append(e)
    assert tables, name
    for t in tables:
        if not t["th"]:
            continue
        assert all(th["ID"] is not None for th in t["th"])
        assert all(len(td["A"].get("/Headers") or []) >= 1 for td in t["td"]), name


@pytest.mark.parametrize("name", FIXTURES)
def test_heading_levels_run_in_order(name):
    levels = headings(pdf_of(name))
    assert levels and levels[0] == 1, (name, levels[:5])
    for prev, cur in zip(levels, levels[1:]):
        assert cur <= prev + 1, (name, levels)


@pytest.mark.parametrize("name", FIXTURES)
def test_every_link_annotation_is_in_a_link_element(name):
    r = _reader(pdf_of(name))
    tree = r.trailer["/Root"]["/StructTreeRoot"].get_object()
    nums = tree["/ParentTree"].get_object()["/Nums"]
    parents = {int(nums[i]): nums[i + 1] for i in range(0, len(nums), 2)}
    links = 0
    for page in r.pages:
        for a in page.get("/Annots") or []:
            a = a.get_object()
            if a.get("/Subtype") != "/Link":
                continue
            links += 1
            el = parents[int(a["/StructParent"])].get_object()
            assert el["/S"] == "/Link", (name, a.get("/Contents"), el["/S"])
            assert a.get("/Contents")
    # A letter has no contents and no finding details to link to.
    assert links or name == "letter", name


def test_heat_map_cells_name_their_outcome():
    """Colour is never the only cue: each heat map cell prints its outcome."""
    from tests.report_factories import pdf_pages_text
    text = " ".join(pdf_pages_text(pdf_of("all-blocks")))
    assert "T1190" in text and "Not detected" in text and "Detected" in text


# ── house rule: no opacity on text ─────────────────────────────────────────

def test_no_opacity_in_the_paged_stylesheets_templates_or_charts():
    """``opacity`` makes a transparency group the tagger leaves untagged
    (veraPDF 7.1-3). Use a colour token. (The draft watermark's
    ``fill-opacity`` is inside an SVG drawn as a page background, an
    artifact; it is built in watermark.py, not here.)"""
    paths = [*(PAGED / "css").glob("*"), *(PAGED / "templates").rglob("*.j2"),
             PAGED.parent / "svg.py"]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        code = re.sub(r"/\*.*?\*/", "", text, flags=re.S)        # CSS comments
        code = re.sub(r"\{#.*?#\}", "", code, flags=re.S)        # Jinja comments
        code = re.sub(r'"""[\s\S]*?"""', "", code)               # docstrings
        code = "\n".join(line.split("#", 1)[0] if path.suffix == ".py" else line for line in code.splitlines())
        assert not re.search(r"(?<![\w-])opacity\s*[:=]", code), path.name


# ── password ───────────────────────────────────────────────────────────────

def test_a_password_keeps_accessibility_and_extraction_permissions_and_the_tags():
    from utils.reports.pdf_security import ACCESSIBILITY_BIT, EXTRACT_BIT
    pdf = pdf_of("all-blocks", password="s3cret-pass")
    r = _reader(pdf, "s3cret-pass")
    enc = r.trailer["/Encrypt"].get_object()
    assert (int(enc["/V"]), int(enc["/R"])) == (5, 6)               # AES-256
    p = int(enc["/P"]) & 0xFFFFFFFF
    assert p & ACCESSIBILITY_BIT and p & EXTRACT_BIT
    assert r.user_access_permissions is not None
    # Tags, language and metadata survive the encryption.
    cat = r.trailer["/Root"]
    assert str(cat["/Lang"]) == "en" and cat["/MarkInfo"]["/Marked"] in (True, "true")
    assert "pdfuaid:part" in cat["/Metadata"].get_object().get_data().decode("utf-8", "replace")
    assert figures(pdf, "s3cret-pass") == figures(pdf_of("all-blocks"))
    # Without the password: nothing.
    from pypdf import PdfReader
    assert not PdfReader(io.BytesIO(pdf)).decrypt("wrong")


def test_encrypt_pdf_sets_the_permissions_explicitly(monkeypatch):
    """Spelled out, not pypdf's default: a change there cannot drop them."""
    from utils.reports import pdf_security
    seen = {}
    from pypdf import PdfWriter
    real = PdfWriter.encrypt

    def spy(self, *a, **kw):
        seen.update(kw)
        return real(self, *a, **kw)
    monkeypatch.setattr(PdfWriter, "encrypt", spy)
    pdf_security.encrypt_pdf(pdf_of("letter"), "pw")
    flag = int(seen["permissions_flag"])
    assert flag & pdf_security.ACCESSIBILITY_BIT and flag & pdf_security.EXTRACT_BIT
    assert seen["algorithm"] == "AES-256"


# ── the fixture writer CI runs ─────────────────────────────────────────────

def test_write_all_writes_every_fixture(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "render", lambda name, **attrs: (pdf_of(name, draft=bool(attrs.get("draft"))),
                                                           ["boom"] if name == "letter" else []))
    files, problems = F.write_all(str(tmp_path))
    names = sorted(p.name for p in files)
    assert problems == {"letter.pdf": ["boom"]}
    assert names == sorted([f"{n}.pdf" for n in F.FIXTURES] + ["all-blocks-draft.pdf"])
    assert all((tmp_path / n).read_bytes().startswith(b"%PDF-") for n in names)
