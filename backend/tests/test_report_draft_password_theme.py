"""Report presentation: the theme's risk-overview / attack-graph toggles
(R21) in the schema and the HTML report; the HTML findings summary; draft
copies (banner) and the optional PDF password, which is never stored. The
PDF's own (cover fit, watermark, encryption) are in test_paged_*.py."""

from __future__ import annotations

import io
import json
import re
import uuid
import zipfile
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from models.report_layout import SectionType
from tests.report_factories import _SECTIONS, _engagement, _finding, _payload, _section, pdf_pages_text


def _theme(**over):
    """A theme stand-in: every attribute the generators read is None (the
    generator default) unless given."""
    class _T(SimpleNamespace):
        def __getattr__(self, name):
            return None
    return _T(**over)


# ── R21: risk overview / attack graph toggles ───────────────────────────

def test_theme_model_and_schema_have_the_toggles():
    from models.report_theme import ReportTheme
    from schemas.report_theme import ReportThemeCreate, ReportThemeResponse, ReportThemeUpdate
    cols = ReportTheme.__table__.c
    for name in ("show_risk_overview", "show_attack_graph"):
        assert cols[name].nullable and "true" in str(cols[name].server_default.arg).lower()
        assert getattr(ReportThemeCreate(name="x"), name) is True
        assert name in ReportThemeUpdate.model_fields and name in ReportThemeResponse.model_fields


def test_attack_graph_and_overview_toggles_reach_html():
    # The PDF's are in test_paged_content.py.
    from utils.reports import HTMLReportGenerator
    html = HTMLReportGenerator(_engagement(), _SECTIONS, [_finding("A")], [],
                               theme=_theme(show_attack_graph=False, show_risk_overview=False)).generate()
    th = _payload(html)["theme"]
    assert th["graph"] is False and th["overview"] is False


# ── HTML: findings summary, theme colours, draft banner ─────────────────

def test_html_viewer_has_the_findings_summary():
    from utils.reports.html_template import assembled_template
    page = assembled_template()
    # Built from the findings payload (so the layout rule and the "at or
    # below" ceiling apply), each row linking to its finding.
    assert "function findingsSummary()" in page
    assert 'href="#findings/${esc(f.id)}"' in page
    assert "Findings summary" in page


def test_html_payload_theme_and_draft():
    from utils.reports import HTMLReportGenerator
    theme = _theme(table_header_bg="#112233", table_header_text="#FFFFFF", show_finding_severity_bar=False)
    g = HTMLReportGenerator(_engagement(), _SECTIONS, [_finding("A")], [], theme=theme)
    data = _payload(g.generate())
    assert data["theme"]["th"] == {"bg": "#112233", "fg": "#FFFFFF"}
    assert data["theme"]["sevbar"] is False
    assert "draft" not in data["meta"]
    g = HTMLReportGenerator(_engagement(), _SECTIONS, [_finding("A")], [], theme=_theme(table_header_bg="red;x"))
    g.draft = True
    data = _payload(g.generate())
    assert data["meta"]["draft"] is True
    assert "th" not in data["theme"]          # not a colour: not passed on


# ── Draft (PDF) ─────────────────────────────────────────────────────────
# The watermark and the password: tests/test_paged_engine.py.

def test_pdf_draft_keeps_the_marking_banner():
    from tests.report_factories import _profile
    from utils.reports import PagedReportGenerator
    g = PagedReportGenerator(_engagement(default="S"), _SECTIONS, [_finding("A")], [], marking_profile=_profile())
    g.draft = True
    texts = pdf_pages_text(g.generate())
    assert all("SECRET" in t for t in texts[1:])


def test_report_configuration_draft_and_password_rules():
    from schemas.report import ReportConfiguration
    base = {"engagement_id": "e", "layout_id": "l"}
    assert ReportConfiguration(**base).draft is True
    cfg = ReportConfiguration(**base, pdf_password="hunter2 !")
    assert cfg.pdf_password.get_secret_value() == "hunter2 !"
    # Never shown by repr / dumps.
    assert "hunter2" not in repr(cfg) and "hunter2" not in cfg.model_dump_json()
    for bad in ("", "x" * 33, "pässwörd", "tab\there"):
        with pytest.raises(ValidationError):
            ReportConfiguration(**base, pdf_password=bad)
    with pytest.raises(ValidationError):
        ReportConfiguration(**base, report_format="html", pdf_password="secret")


# ── Word draft banner ───────────────────────────────────────────────────

def _docx_template(*paragraphs: str, header: str = "") -> bytes:
    from docx import Document
    d = Document()
    for p in paragraphs:
        d.add_paragraph(p)
    if header:
        d.sections[0].header.paragraphs[0].text = header
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_word_draft_banner_in_body_and_header():
    from utils.reports.word.render import render_docx
    # The header is a template too (docxtpl swaps the rendered one in).
    tpl = _docx_template("Hello {{ name }}", header="Prepared for {{ name }}")
    out = render_docx(tpl, {"name": "ACME"}, {}, draft=True)
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        body = z.read("word/document.xml").decode()
        headers = [z.read(n).decode() for n in z.namelist() if re.match(r"word/header\d*\.xml", n)]
    assert body.index("DRAFT") < body.index("Hello ACME")
    [header] = [h for h in headers if "Prepared for ACME" in h]
    assert header.index("DRAFT") < header.index("Prepared for ACME")
    plain = render_docx(_docx_template("Hello {{ name }}"), {"name": "ACME"}, {})
    with zipfile.ZipFile(io.BytesIO(plain)) as z:
        assert "DRAFT" not in z.read("word/document.xml").decode()


# ── Saved settings: draft recorded, password never ──────────────────────

@pytest.fixture
def mem_storage(monkeypatch):
    from utils.storage import storage_service
    store: dict[str, bytes] = {}

    async def upload_file(body, key, content_type=None):
        store[key] = body
        return key
    monkeypatch.setattr(storage_service, "upload_file", upload_file)
    return store


async def test_saved_settings_record_draft_and_not_the_password(client, db_session, make_user, authenticate_as,
                                                                mem_storage, caplog):
    from models.engagement_report import EngagementReport
    from models.report_layout import ReportLayout
    from tests.factories import _make_engagement
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Main")
    db_session.add(layout)
    await db_session.flush()
    authenticate_as(admin)

    async def save(settings):
        r = await client.post("/reports/save-to-engagement",
                              data={"engagement_id": eng.id, "filename": "r.pdf", "settings": json.dumps(settings)},
                              files={"file": ("r.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")})
        assert r.status_code == 201, r.text
        return (await db_session.execute(select(EngagementReport).where(
            EngagementReport.id == r.json()["report_id"]))).scalar_one()

    base = {"layout_id": layout.id, "report_format": "pdf", "exclude_severities": []}
    # An older client (or a hand-written call) sending the password: dropped.
    rep = await save({**base, "draft": False, "pdf_password": "Tr0ub4dor&3"})
    assert rep.settings["draft"] is False and rep.settings["password_protected"] is True
    assert "pdf_password" not in rep.settings and "Tr0ub4dor" not in json.dumps(rep.settings)
    # What the app sends: the flag instead of the password.
    rep = await save({**base, "password_protected": True})
    assert rep.settings["password_protected"] is True and rep.settings["draft"] is True
    rep = await save(base)
    assert "password_protected" not in rep.settings
    assert "Tr0ub4dor" not in caplog.text


async def test_generate_applies_draft_and_password(client, db_session, make_user, authenticate_as, caplog):
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Main")
    db_session.add(layout)
    db_session.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.TEXT,
                                 title="Intro", content="Hello", sort_order=0))
    await db_session.flush()
    authenticate_as(admin)
    base = {"engagement_id": eng.id, "layout_id": layout.id, "report_format": "pdf"}
    r = await client.post("/reports/generate", json={**base, "pdf_password": "s3cret-pw"})
    assert r.status_code == 200, r.text
    assert b"/Encrypt" in r.content
    r = await client.post("/reports/generate", json={**base, "report_format": "html", "pdf_password": "x"})
    assert r.status_code == 422
    r = await client.post("/reports/generate", json={**base, "report_format": "html"})
    assert r.status_code == 200 and _payload(r.text)["meta"].get("draft") is True
    r = await client.post("/reports/generate", json={**base, "report_format": "html", "draft": False})
    assert "draft" not in _payload(r.text)["meta"]
    assert "s3cret-pw" not in caplog.text
