"""Golden-file tests for report output. One representative engagement (every
section type, findings at each severity with markdown, custom fields and
per-item marks, a test case tree, cleanup items) is rendered under two
marking setups (an IC/DoD ladder with inline portion marks and a ceiling,
and TLP 2.0) plus unmarked. The HTML and Markdown documents are compared with
checked-in goldens under tests/fixtures/reports, so a change to wording,
order, escaping or a portion mark shows up as a diff to review.

The PDF isn't byte-stable across ReportLab versions, so it gets the marking
contract instead: the banner on every page (top and bottom for IC/DoD, top
only for TLP) and the portion marks in the text.

After an intended change:  UPDATE_GOLDEN=1 python -m pytest tests/test_report_golden.py
"""

from __future__ import annotations

import json
import os
import re
import zlib
from pathlib import Path

import pytest

# The fixture engagement is shared with the paged engine tests.
from tests.report_factories import GOLDEN_FIXED_NOW as FIXED_NOW, GOLDEN_PROFILES as PROFILES, golden_report as _build
from tests.report_factories import pdf_pages_text

GOLDEN = Path(__file__).parent / "fixtures" / "reports"
UPDATE = os.getenv("UPDATE_GOLDEN") == "1"

@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    import utils.reports.content as content
    import utils.reports.markdown_report as md
    import utils.reports.pdf.cover as cover
    for mod in (content, md, cover):
        monkeypatch.setattr(mod, "utcnow", lambda: FIXED_NOW)
    # Reports print the app version; pin it so a release bump isn't a golden diff.
    import version
    monkeypatch.setattr(version, "VERSION", "0.0.0-golden")


def _check(text: str, name: str):
    path = GOLDEN / name
    if UPDATE or not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if not UPDATE:
            pytest.fail(f"wrote missing golden {name}; review it and re-run")
        return
    assert text == path.read_text(encoding="utf-8"), (
        f"{name} differs; if intended, regenerate with UPDATE_GOLDEN=1 and review the diff")


@pytest.mark.parametrize("scheme", sorted(PROFILES))
def test_markdown_matches_golden(scheme):
    from utils.reports import MarkdownReportGenerator
    _check(MarkdownReportGenerator(**_build(scheme)).generate(), f"report_{scheme}.md")


def _html_payload(html: str) -> dict:
    """The report data the interactive HTML viewer renders. The rest of the
    document is the fixed viewer template (report_templates/interactive)."""
    import json
    m = re.search(r"window\.__REPORT__ = (\{.*?\});\n", html)
    assert m, "payload not found in the HTML report"
    return json.loads(m.group(1))


@pytest.mark.parametrize("scheme", sorted(PROFILES))
def test_html_payload_matches_golden(scheme):
    import json
    from utils.reports import HTMLReportGenerator
    html = HTMLReportGenerator(**_build(scheme)).generate()
    _check(json.dumps(_html_payload(html), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
           f"report_{scheme}.html.json")


@pytest.mark.parametrize("hostile", ["</script><script>alert(1)</script>", "<!--<script>", "</SCRIPT >"])
def test_html_payload_cannot_leave_its_script_element(hostile):
    from utils.reports import HTMLReportGenerator
    built = _build("ic")
    built["findings"][0].title = hostile
    built["engagement"].client_name = hostile
    html = HTMLReportGenerator(**built).generate()
    start = html.index("window.__REPORT__")
    end = html.index(";\n", start)
    assert "<" not in html[start:end], "a raw '<' inside the payload"
    assert hostile in json.dumps(_html_payload(html), ensure_ascii=False), "the value still round-trips"


# ── PDF marking contract ────────────────────────────────────────────────

@pytest.mark.parametrize("scheme,banner,marks", [
    # IC/DoD: a strip top and bottom; TLP: a chip in the header and footer.
    ("ic", "SECRET", {"SQL injection in search": "(S)", "Verbose server banner": "(U)",
                      "Kerberoastable service account": "(C)"}),
    ("tlp", "TLP:AMBER", {"SQL injection in search": "TLP:AMBER", "Verbose server banner": "TLP:CLEAR",
                          "Kerberoastable service account": "TLP:GREEN"}),
])
def test_pdf_banner_on_every_page_and_portion_marks(scheme, banner, marks):
    from utils.reports import PDFReportGenerator
    pages = pdf_pages_text(PDFReportGenerator(**_build(scheme), theme=None, storage=None).generate())
    assert len(pages) >= 3, "the fixture spans several pages"
    for i, text in enumerate(pages, 1):
        assert text.count(banner) >= 2, f"page {i}: banner {banner!r} drawn {text.count(banner)}x"
    body = " ".join(pages)
    for title, mark in marks.items():
        assert re.search(rf"F\d\d\s+{re.escape(mark)}\s+{re.escape(title)}", body), (title, mark)
    # Raw HTML in author markdown prints as the literal text, as the HTML
    # report shows it (escaped), never as markup. (The old raw-stream text
    # reader happened not to see the "<script>" run; pypdf does.)
    assert "ACME engaged us for two weeks. <script>alert(1)</script> Key risks" in body


def test_pdf_unmarked_has_no_banner():
    from utils.reports import PDFReportGenerator
    body = " ".join(pdf_pages_text(PDFReportGenerator(**_build("unmarked"), theme=None, storage=None).generate()))
    assert "SQL injection in search" in body
    # (The theme's default footer says "CONFIDENTIAL"; that's not a marking.)
    assert not re.search(r"\bSECRET\b|UNCLASSIFIED|TLP:|\((U|C|S|TS)\)", body)
