"""Report themes: fonts offered and used in PDF output."""

from __future__ import annotations
import pytest


@pytest.mark.parametrize("font", ["Helvetica", "Times-Roman", "Courier"])
def test_pdf_builds_in_each_theme_font(font):
    """Bold faces were built as font + "-Bold", which doesn't exist for Times."""
    from types import SimpleNamespace
    from tests.report_factories import _SECTIONS, _engagement, _finding, _tc
    from utils.reports import PDFReportGenerator

    theme = SimpleNamespace(font_family=font)
    pdf = PDFReportGenerator(_engagement(), _SECTIONS, [_finding("F", description="**bold** text")],
                             [_tc("T", description="# Heading\n\nbody")], [], theme=theme).generate()
    data = pdf.getvalue() if hasattr(pdf, "getvalue") else pdf
    assert data[:4] == b"%PDF"


def test_theme_font_is_one_of_the_offered_families():
    from pydantic import ValidationError
    from schemas.report_theme import ReportThemeUpdate
    assert ReportThemeUpdate(font_family="Times-Roman").font_family == "Times-Roman"
    with pytest.raises(ValidationError):
        ReportThemeUpdate(font_family="Comic Sans")
