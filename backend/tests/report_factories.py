"""In-memory builders for the report tests: SimpleNamespace stand-ins for
findings, evidence, test cases, sections, an engagement and a marking
profile, plus ``_payload`` to read the interactive HTML report's embedded
data. Shared by the report content / HTML / PDF / JSON-export tests."""

from __future__ import annotations
import json
import re
import uuid
from models.report_layout import SectionType
from datetime import datetime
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
    """Text on each page, in page order, extracted with pypdf, so it reads
    both PDF engines (ReportLab's plain content streams and WeasyPrint's
    subset fonts). Whitespace is collapsed to single spaces. A file that
    needs a password to open yields no pages.

    pypdf can return very small text letter-spaced ("D i s t r i b u t e");
    compare with whitespace removed where that matters."""
    import io
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf))
    if reader.is_encrypted and not reader.decrypt(""):
        return []
    return [" ".join((page.extract_text() or "").split()) for page in reader.pages]


# ── the golden-file engagement ──────────────────────────────────────────────

GOLDEN_FIXED_NOW = datetime(2026, 11, 28, 9, 30, 0)

IC_LEVELS = [
    {"abbreviation": "U", "rank": 0, "full_name": "UNCLASSIFIED", "banner_color": "#007A33", "text_color": "#FFFFFF"},
    {"abbreviation": "C", "rank": 1, "full_name": "CONFIDENTIAL", "banner_color": "#0033A0", "text_color": "#FFFFFF"},
    {"abbreviation": "S", "rank": 2, "full_name": "SECRET", "banner_color": "#C8102E", "text_color": "#FFFFFF"},
    {"abbreviation": "TS", "rank": 3, "full_name": "TOP SECRET", "banner_color": "#FF8C00", "text_color": "#000000"},
]
TLP_LEVELS = [
    {"abbreviation": "CLEAR", "rank": 0, "banner_color": "#FFFFFF", "text_color": "#000000"},
    {"abbreviation": "GREEN", "rank": 1, "banner_color": "#33FF00", "text_color": "#000000"},
    {"abbreviation": "AMBER", "rank": 2, "banner_color": "#FFC000", "text_color": "#000000"},
    {"abbreviation": "RED", "rank": 3, "banner_color": "#FF0033", "text_color": "#FFFFFF"},
]


def _golden_profile(scheme, levels, **over):
    base = dict(scheme=scheme, levels=levels, inline_portion_marks=True, static_heading_marks=None,
                image_mark_anchors=[], table_mark_anchors=[], table_per_row_marks=False,
                stamp_images=False, show_legend=True, distribution_statement="Distribution limited to the client.")
    base.update(over)
    return SimpleNamespace(**base)


GOLDEN_PROFILES = {
    "unmarked": None,
    "ic": _golden_profile("IC_DOD", IC_LEVELS),
    "tlp": _golden_profile("TLP_2_0", TLP_LEVELS, distribution_statement=None),
}
# Per-scheme item levels: (engagement default, ceiling, high finding, info finding, test case, section)
GOLDEN_LEVELS = {
    "unmarked": (None, None, None, None, None, None),
    "ic": ("C", "S", "TS", "U", "U", "S"),     # TS clamps to the S ceiling
    "tlp": ("GREEN", None, "AMBER", "CLEAR", "CLEAR", "AMBER"),
}


def golden_report(scheme):
    """The golden-file engagement (tests/test_report_golden.py) as generator
    keyword arguments, under the ``unmarked``, ``ic`` or ``tlp`` profile."""
    default, ceiling, hi, info, tc_level, sec_level = GOLDEN_LEVELS[scheme]
    eng = SimpleNamespace(id="e-1", name="Op Nightfall", client_name="ACME <Corp>", default_classification_level=default,
              default_classification_suffix=None, ceiling_classification_level=ceiling)
    web, dc = SimpleNamespace(id="a-1", name="portal.acme.test"), SimpleNamespace(id="a-2", name="dc01")

    def finding(fid, title, severity, **over):
        base = dict(id=fid, title=title, severity=severity, status="OPEN", category=None, score_model=None,
                    score_inputs=None, cvss_score=None, cvss_vector=None, description="", impact="",
                    steps_to_reproduce="", technical_details="", mitigations="", references="",
                    custom_fields={}, assets=[], evidence=[], classification_level=None, classification_suffix=None)
        base.update(over)
        return SimpleNamespace(**base)

    findings = [
        finding("f-3", "Verbose server banner", "INFO", status="REMEDIATED", assets=[web], classification_level=info,
                description="The `Server` header discloses *nginx 1.24.0*."),
        finding("f-1", "SQL injection in search", "CRITICAL", category="Injection", assets=[web, dc],
                cvss_score=9.8, cvss_vector="CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
                description="The **q** parameter is concatenated into SQL.\n\n- union-based\n- time-based",
                impact="Full read of the `users` table.", steps_to_reproduce="1. Send `q='`\n2. Observe the error",
                technical_details="```sql\nSELECT * FROM items WHERE name LIKE '%{q}%'\n```",
                mitigations="Use parameterised queries.", references="https://owasp.org/www-community/attacks/SQL_Injection",
                custom_fields={"ticket": "SEC-101"}, classification_level=hi),
        finding("f-2", "Kerberoastable service account <svc_sql>", "HIGH", status="VERIFIED", assets=[dc],
                description="SPN set on a user account with a weak password & no AES.", mitigations="Rotate to a gMSA."),
        finding("f-4", "SMB signing not required", "MEDIUM", assets=[dc], description="Relay is possible."),
        finding("f-5", "Missing HSTS", "LOW", assets=[web], description="No `Strict-Transport-Security` header."),
    ]

    def tc(tid, title, parent=None, **over):
        base = dict(id=tid, title=title, parent_id=parent, category="Web", is_executed=False, is_successful=None,
                    description="", steps="", expected_result="", actual_result="", notes="", assets=[],
                    findings=[], classification_level=None, classification_suffix=None)
        base.update(over)
        return SimpleNamespace(**base)

    testcases = [
        tc("t-2", "SQLi in search", parent="t-1", is_executed=True, is_successful=True, steps="Fuzz `q`",
           findings=[findings[1]], classification_level=tc_level),
        tc("t-1", "Input validation", is_executed=True, is_successful=False),
        tc("t-3", "Kerberoasting", category="AD", description="Request TGS for SPN accounts."),
    ]
    cleanup = [
        SimpleNamespace(id="c-1", title="Implant on dc01", artifact_type="FILE", status="PENDING", location="C:\\Windows\\Temp\\a.exe",
            description="Beacon dropped during lateral movement.", assets=[dc], findings=[], testcases=[],
            classification_level=None, classification_suffix=None, cleaned_at=None, cleaned_by=None, notes=None,
            cleanup_notes=None),
        SimpleNamespace(id="c-2", title="Test account", artifact_type="ACCOUNT", status="CLEANED", location="CORP\\rw_test",
            description="Created for the spray.", assets=[], findings=[], testcases=[], classification_level=None,
            classification_suffix=None, cleaned_at=GOLDEN_FIXED_NOW, cleaned_by=None, notes=None, cleanup_notes=None),
    ]

    def section(kind, title, content="", level=None):
        return SimpleNamespace(section_type=kind, title=title, content=content, page_break_before=False,
                   classification_level=level, classification_suffix=None)

    sections = [
        section(SectionType.TEXT, "Executive Summary",
                "ACME engaged us for **two weeks**. <script>alert(1)</script> Key risks:\n\n1. Injection\n2. AD hygiene",
                level=sec_level),
        section(SectionType.FINDINGS, "Findings"),
        section(SectionType.TESTCASES, "Test Cases"),
        section(SectionType.CLEANUP_ARTIFACTS, "Cleanup"),
        section(SectionType.TEXT, "Appendix", "| Tool | Version |\n|---|---|\n| nmap | 7.94 |"),
    ]
    return dict(engagement=eng, sections=sections, findings=findings, testcases=testcases,
                cleanup_artifacts=cleanup, marking_profile=GOLDEN_PROFILES[scheme])
