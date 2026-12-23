"""A layout's own cover title and subtitle (``settings.cover_title`` /
``cover_subtitle``) over the theme's, report variables filled in, in every
format that prints a title; the executive brief's starting layout reads
"Executive brief".
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from schemas.report_layout import LayoutSettings
from tests.report_factories import _engagement, _finding, pdf_pages_text
from utils.reports.blocks import legacy
from utils.reports.content import build_report_document


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


THEME = SimpleNamespace(cover_title="Security Assessment Report", cover_subtitle="Theme subtitle",
                        show_cover_page=True)


def _blk(kind, title=""):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=legacy.section_type_for(kind),
                           title=title or kind, content="", options=None, content_ref_id=None,
                           classification_level=None, classification_suffix=None, page_break_before=False)


def _layout():
    return [_blk("cover", "Cover"), _blk("findings_summary", "Summary"), _blk("finding_details", "Details")]


def _doc(settings, theme=THEME):
    return build_report_document(_engagement(), _layout(), [_finding("One", "HIGH")], [], theme=theme,
                                 layout_settings=settings)


def test_layout_cover_title_wins_over_the_theme():
    assert _doc({}).title == "Security Assessment Report"
    assert _doc({"cover_title": "Executive brief"}).title == "Executive brief"
    assert _doc({"cover_title": None}).title == "Security Assessment Report"
    assert _doc({"cover_title": "   "}).title == "Security Assessment Report"     # blank: the theme's
    assert _doc({"cover_title": "Brief"}, theme=None).title == "Brief"


def test_variables_are_filled_in_the_layout_title_and_subtitle():
    doc = _doc({"cover_title": "Brief for {{ engagement.client }}",
                "cover_subtitle": "{{ engagement.name }} · {{ nope.thing }}"})
    assert doc.title == "Brief for ACME"
    assert doc.subtitle == "Op · "          # an unknown variable prints as nothing
    assert any(i["where"] == "the cover subtitle" and "nope.thing" in i["unknown"] for i in doc.variable_issues)
    assert _doc({}).subtitle == "Theme subtitle"


def test_layout_settings_schema():
    s = LayoutSettings(cover_title="Executive brief", cover_subtitle="For the board")
    assert s.model_dump()["cover_title"] == "Executive brief"
    assert LayoutSettings().model_dump()["cover_title"] is None
    with pytest.raises(ValidationError):
        LayoutSettings(cover_title="x" * 501)


def test_paged_cover_and_other_formats_print_it():
    from utils.reports.markdown_report import MarkdownReportGenerator
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.word.generator import DocxReportGenerator
    inputs = {"layout_settings": {"cover_title": "Executive brief", "cover_subtitle": "For {{ engagement.client }}"}}
    args = (_engagement(), _layout(), [_finding("One", "HIGH")], [])
    pdf = PagedReportGenerator(*args, [], theme=THEME, block_inputs=inputs).generate()
    first = " ".join(pdf_pages_text(pdf)[0].split())
    assert "Executive brief" in first and "For ACME" in first and "Security Assessment Report" not in first
    md = MarkdownReportGenerator(*args, theme=THEME, block_inputs=inputs).generate()
    assert md.splitlines()[0].startswith("# Executive brief")
    ctx, _ = DocxReportGenerator(*args, theme=THEME, block_inputs=inputs).build_payload()
    assert ctx["report"]["title"] == "Executive brief" and ctx["report"]["subtitle"] == "For ACME"


def test_every_starting_layout_sets_its_own_cover_title():
    # 2.9: each starting layout, the letters too (their PDF Title and
    # Subject), names itself; none prints the theme's red team title.
    from utils.reports.starting_layouts import by_slug
    assert by_slug("executive-brief").settings == {"cover_title": "Executive brief", "kind": "letter"}
    assert by_slug("retest-letter").settings["cover_title"] == "Retest Letter"
    assert by_slug("attestation-letter").settings["cover_title"] == "Attestation Letter"
