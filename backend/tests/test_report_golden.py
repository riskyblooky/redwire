"""Golden-file tests for report output. One representative engagement (every
section type, findings at each severity with markdown, custom fields and
per-item marks, a test case tree, cleanup items) is rendered under two
marking setups (an IC/DoD ladder with inline portion marks and a ceiling,
and TLP 2.0) plus unmarked. The HTML and Markdown documents are compared with
checked-in goldens under tests/fixtures/reports, so a change to wording,
order, escaping or a portion mark shows up as a diff to review.

The PDF (same engagement) has its own per-page golden text and marking
contract in tests/test_paged_marking.py.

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

GOLDEN = Path(__file__).parent / "fixtures" / "reports"
UPDATE = os.getenv("UPDATE_GOLDEN") == "1"

@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch):
    import utils.reports.content as content
    import utils.reports.markdown_report as md
    for mod in (content, md):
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
