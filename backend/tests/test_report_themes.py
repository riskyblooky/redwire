"""Report themes: the legacy font families offered."""

from __future__ import annotations
import pytest


def test_theme_font_is_one_of_the_offered_families():
    from pydantic import ValidationError
    from schemas.report_theme import ReportThemeUpdate
    assert ReportThemeUpdate(font_family="Times-Roman").font_family == "Times-Roman"
    with pytest.raises(ValidationError):
        ReportThemeUpdate(font_family="Comic Sans")
