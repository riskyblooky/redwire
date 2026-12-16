"""In-memory builders for the report tests: SimpleNamespace stand-ins for
findings, evidence, test cases, sections, an engagement and a marking
profile, plus ``_payload`` to read the interactive HTML report's embedded
data. Shared by the report content / HTML / PDF / JSON-export tests."""

from __future__ import annotations
import json
import re
import uuid
from models.report_layout import SectionType
from types import SimpleNamespace


def _id():
    return str(uuid.uuid4())


def _finding(title, severity="HIGH", **over):
    base = dict(id=_id(), title=title, severity=severity, status="OPEN", category=None,
                score_model=None, score_inputs=None, cvss_score=None, cvss_vector=None,
                description="desc", impact="", steps_to_reproduce="", technical_details="",
                mitigations="", references="", custom_fields={}, assets=[], evidence=[],
                classification_level=None, classification_suffix=None)
    base.update(over)
    return SimpleNamespace(**base)


def _evidence(**over):
    base = dict(id=_id(), include_in_report=True, filename="k", mime_type="application/pdf",
                description="proof", original_filename="p.pdf",
                classification_level=None, classification_suffix=None)
    base.update(over)
    return SimpleNamespace(**base)


def _tc(title, parent_id=None, **over):
    base = dict(id=_id(), title=title, parent_id=parent_id, category="Web", is_executed=False,
                is_successful=None, description="", steps="", expected_result="", actual_result="",
                notes="", assets=[], findings=[], classification_level=None, classification_suffix=None)
    base.update(over)
    return SimpleNamespace(**base)


def _section(kind, title, level=None):
    return SimpleNamespace(section_type=kind, title=title, content="Body", page_break_before=False,
                           classification_level=level, classification_suffix=None)


def _engagement(default=None, ceiling=None):
    return SimpleNamespace(name="Op", client_name="ACME", default_classification_level=default,
                           default_classification_suffix=None, ceiling_classification_level=ceiling)


_LEVELS = [
    {"abbreviation": "U", "rank": 0, "full_name": "UNCLASSIFIED", "banner_color": "#007A33"},
    {"abbreviation": "C", "rank": 1, "full_name": "CONFIDENTIAL", "banner_color": "#0033A0"},
    {"abbreviation": "S", "rank": 2, "full_name": "SECRET", "banner_color": "#C8102E"},
    {"abbreviation": "TS", "rank": 3, "full_name": "TOP SECRET", "banner_color": "#FF8C00"},
]


def _profile(**over):
    base = dict(scheme="IC_DOD", levels=_LEVELS, inline_portion_marks=True, static_heading_marks=None,
                image_mark_anchors=[], table_mark_anchors=[], table_per_row_marks=False,
                stamp_images=False, show_legend=True, distribution_statement="Handle with care")
    base.update(over)
    return SimpleNamespace(**base)


def _payload(html: str) -> dict:
    m = re.search(r"window\.__REPORT__ = (\{.*?\});\n", html, re.S)
    assert m, "report payload not embedded"
    return json.loads(m.group(1).replace("<\\/", "</"))


_SECTIONS = [
    _section(SectionType.TEXT, "Intro"),
    _section(SectionType.FINDINGS, "Findings"),
    _section(SectionType.TESTCASES, "Tests"),
]


def pdf_pages_text(pdf: bytes) -> list[str]:
    """Text drawn on each page, from the content streams (ReportLab writes
    one ASCII85 + Flate stream per page, in page order)."""
    import base64
    import re
    import zlib
    pages = []
    for m in re.finditer(rb"stream\r?\n(.*?)\s*endstream", pdf, re.DOTALL):
        raw = m.group(1).strip()
        try:
            if raw.endswith(b"~>"):
                raw = base64.a85decode(raw[:-2].removeprefix(b"<~"))
            data = zlib.decompress(raw)
        except (zlib.error, ValueError):
            continue
        if b" Tj" in data or b"TJ" in data:
            strings = re.findall(rb"\((.*?)(?<!\\)\)\s*Tj", data)
            pages.append(" ".join(re.sub(rb"\\([()\\])", rb"\1", t).decode("latin-1") for t in strings))
    return pages
