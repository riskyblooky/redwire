"""Report presentation fixes: cover text that fits its box and running
headers cut by width (R15); the theme's table header colours and finding
severity bar (R20) and its risk-overview / attack-graph toggles (R21); the
HTML findings summary; draft copies (watermark / banner) and the optional
PDF password, which is never stored."""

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


def _pdf(findings=None, sections=None, engagement=None, theme=None, **attrs):
    from utils.reports.pdf.generator import PDFReportGenerator
    g = PDFReportGenerator(engagement or _engagement(), sections or _SECTIONS,
                           findings if findings is not None else [_finding("SQL injection")], [], theme=theme)
    for k, v in attrs.items():
        setattr(g, k, v)
    return g


# ── R15: cover and running header fit by measured width ─────────────────

def test_fit_helpers_measure_and_ellipsize():
    from utils.reports.pdf.fonts import ELLIPSIS, ellipsize, fit_lines, text_width, wrap_text
    font = "Helvetica-Bold"
    assert ellipsize("short", font, 8, 200) == "short"
    cut = ellipsize("word " * 80, font, 8, 200)
    assert cut.endswith(ELLIPSIS) and text_width(cut, font, 8) <= 200
    # A single word wider than the line is broken, never left overflowing.
    for line in wrap_text("x" * 300, font, 12, 150):
        assert text_width(line, font, 12) <= 150
    lines, size = fit_lines("A " * 10 + "Report", font, (34, 30, 26, 22), 500, 3)
    assert len(lines) <= 3 and size == 34
    lines, size = fit_lines("Supercalifragilistic " * 30, font, (34, 30, 26, 22), 500, 3)
    assert len(lines) == 3 and size == 22 and lines[-1].endswith(ELLIPSIS)
    assert all(text_width(ln, font, size) <= 500 for ln in lines)


def _record_draws(monkeypatch, module):
    calls = []
    real = module.draw_string

    def spy(canv, x, y, text, font, size, align="left"):
        calls.append((x, y, text, font, size, align))
        real(canv, x, y, text, font, size, align)
    monkeypatch.setattr(module, "draw_string", spy)
    return calls


def test_long_cover_text_stays_inside_the_page(monkeypatch):
    import utils.reports.pdf.cover as cover
    from reportlab.lib.pagesizes import letter
    from utils.reports.pdf.fonts import text_width
    calls = _record_draws(monkeypatch, cover)
    eng = _engagement()
    eng.name = "Operation " + "Extraordinarily Long Engagement Name " * 6
    eng.client_name = "The Very Long Client Name Holdings International " * 3
    theme = _theme(cover_title="Annual Comprehensive Adversary Emulation and Red Team Assessment "
                               "Report For The Board Of Directors And Audit Committee")
    _pdf(engagement=eng, theme=theme).generate()
    W = letter[0]
    left = [c for c in calls if c[5] == "left"]
    assert left, "cover drew nothing"
    for x, _y, text, font, size, _a in left:
        assert x + text_width(text, font, size) <= W - 54 + 0.01, (text, size)
    # The title wrapped onto several lines, and none of it overprints the
    # engagement name: every title line is above the engagement block.
    title_ys = [c[1] for c in left if c[4] >= 22]
    assert len(title_ys) >= 2
    name_ys = [c[1] for c in left if c[2].startswith("Operation") and c[1] < letter[1] * 0.5]
    assert name_ys and min(title_ys) > max(name_ys)


def test_running_header_is_cut_by_width_not_60_chars(monkeypatch):
    import utils.reports.pdf.cover as cover
    from reportlab.lib.pagesizes import letter
    from utils.reports.pdf.fonts import ELLIPSIS, text_width
    calls = _record_draws(monkeypatch, cover)
    eng = _engagement()
    eng.name = "Short words fit " * 20      # 320 characters
    _pdf(engagement=eng).generate()
    W, H = letter
    header = [c for c in calls if abs(c[1] - (H - 28)) < 0.01]
    assert header
    text = header[0][2]
    # Far more than the old fixed 60 characters, cut at the line's width.
    assert len(text) > 60 and text.endswith(ELLIPSIS)
    assert 54 + text_width(text, header[0][3], 8) <= W - 54 + 0.01


def test_header_zones_never_overprint(monkeypatch):
    from utils.reports.pdf.cover import _fit_zones
    from utils.reports.pdf.fonts import text_width
    long = "Zone text " * 30
    left, center, right = _fit_zones(long, long, long, "Helvetica-Bold", 8, 504)
    assert all(text_width(z, "Helvetica-Bold", 8) <= 504 / 3 for z in (left, center, right))
    left, _c, right = _fit_zones(long, None, long, "Helvetica-Bold", 8, 504)
    assert text_width(left, "Helvetica-Bold", 8) + text_width(right, "Helvetica-Bold", 8) <= 504


# ── R20: table header colours and the severity bar ──────────────────────

def _bg_commands(table):
    return [(c[1], c[2], c[3]) for c in table._bkgrndcmds]


def _hex(color):
    return color.hexval().lower().replace("0x", "#")


def test_table_headers_use_the_theme_colours():
    from utils.reports.pdf.findings import FindingsSummaryTable
    theme = _theme(table_header_bg="#123456", table_header_text="#FEDCBA")
    g = _pdf(theme=theme, findings=[_finding("A"), _finding("B", "LOW")])
    elements = []
    g._render_findings_summary(elements)
    [summary] = [e for e in elements if isinstance(e, FindingsSummaryTable)]
    t = summary._build({})
    header_bg = [c for c in _bg_commands(t) if c[0] == (0, 0) and c[1] == (-1, 0)]
    assert header_bg and _hex(header_bg[0][2]) == "#123456"
    assert _hex(t._cellvalues[0][0].style.textColor) == "#fedcba"

    # Tables written in markdown follow the theme too.
    from reportlab.platypus import Table
    from utils.reports.content import NO_MARK
    md = "| Host | Port |\n| --- | --- |\n| a | 22 |\n"
    [tbl] = [f for f in g._md_flowables(md, g.styles["BodyText2"], NO_MARK) if isinstance(f, Table)]
    assert _hex([c for c in _bg_commands(tbl) if c[1] == (-1, 0)][0][2]) == "#123456"


def test_cleanup_table_header_uses_the_theme_colours():
    from reportlab.platypus import Table
    from utils.reports.pdf.generator import PDFReportGenerator
    ca = SimpleNamespace(id=str(uuid.uuid4()), title="implant.exe", name="implant.exe", artifact_type="FILE", status="PRESENT",
                         location="C:\\", description="", cleanup_notes="", assets=[], findings=[],
                         include_in_report=True, classification_level=None, classification_suffix=None,
                         finding_id=None, host=None, created_at=None)
    sections = [_section(SectionType.CLEANUP_ARTIFACTS, "Cleanup")]
    g = PDFReportGenerator(_engagement(), sections, [], [], [ca],
                           theme=_theme(table_header_bg="#0A0B0C", table_header_text="#FFFFFF"))
    elements = []
    g._render_cleanup_artifacts_section(elements, g.doc.sections[0])
    tables = [e for e in elements if isinstance(e, Table) and len(e._cellvalues) > 1]
    assert tables and _hex([c for c in _bg_commands(tables[0]) if c[1] == (-1, 0)][0][2]) == "#0a0b0c"


@pytest.mark.parametrize("show_bar", [True, False, None])
def test_finding_severity_bar_follows_the_theme(show_bar):
    g = _pdf(theme=_theme(show_finding_severity_bar=show_bar, severity_high_color="#AA1122"))
    head, _body = g._finding_card(g.doc.findings[0])
    header_t = head[0]
    bars = [c for c in header_t._linecmds if c[0] == "LINEBEFORE"]
    if show_bar is False:
        assert not bars
    else:
        assert bars and _hex(bars[0][4]) == "#aa1122"


# ── R21: risk overview / attack graph toggles ───────────────────────────

def test_theme_model_and_schema_have_the_toggles():
    from models.report_theme import ReportTheme
    from schemas.report_theme import ReportThemeCreate, ReportThemeResponse, ReportThemeUpdate
    cols = ReportTheme.__table__.c
    for name in ("show_risk_overview", "show_attack_graph"):
        assert cols[name].nullable and "true" in str(cols[name].server_default.arg).lower()
        assert getattr(ReportThemeCreate(name="x"), name) is True
        assert name in ReportThemeUpdate.model_fields and name in ReportThemeResponse.model_fields


def test_risk_overview_toggle_in_pdf():
    on = " ".join(pdf_pages_text(_pdf().generate()))
    off = " ".join(pdf_pages_text(_pdf(theme=_theme(show_risk_overview=False)).generate()))
    assert "RISK OVERVIEW" in on and "RISK OVERVIEW" not in off


def test_attack_graph_toggle_reaches_pdf_and_html(monkeypatch):
    from utils.reports import HTMLReportGenerator
    calls = []
    g = _pdf(theme=_theme(show_attack_graph=False))
    monkeypatch.setattr(g, "_render_attack_graph_section", lambda els: calls.append(1))
    g.generate()
    assert calls == []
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


# ── Draft watermark (PDF) ───────────────────────────────────────────────

def test_pdf_draft_watermark_on_every_page_without_text(monkeypatch):
    import utils.reports.pdf.cover as cover
    pages = []
    real = cover.draw_draft_watermark
    monkeypatch.setattr(cover, "draw_draft_watermark",
                        lambda canv, w, h, **kw: (pages.append(canv.getPageNumber()), real(canv, w, h, **kw)))
    draft = _pdf(draft=True).generate()
    texts = pdf_pages_text(draft)
    # Once per page (cover included; multiBuild draws each page again on
    # its passes, so count the pages of the final pass).
    n_pages = len(texts)
    assert sorted(set(pages)) == list(range(1, n_pages + 1))
    # Vector outlines, not text: extraction and the banner are untouched.
    assert not any("DRAFT" in t for t in texts)
    plain = _pdf().generate()
    assert pdf_pages_text(plain) == texts
    assert len(draft) > len(plain)


def test_pdf_draft_keeps_the_marking_banner():
    from tests.report_factories import _profile
    from utils.reports.pdf.generator import PDFReportGenerator
    g = PDFReportGenerator(_engagement(default="S"), _SECTIONS, [_finding("A")], [], marking_profile=_profile())
    g.draft = True
    texts = pdf_pages_text(g.generate())
    assert all("SECRET" in t for t in texts[1:])


# ── PDF password ────────────────────────────────────────────────────────

def test_pdf_password_encrypts_the_file():
    pdf = _pdf(pdf_password="open sesame").generate()
    assert b"/Encrypt" in pdf
    # The page streams are encrypted: no readable text.
    assert not any("SQL injection" in t for t in pdf_pages_text(pdf))
    enc = re.search(rb"/Encrypt\s+(\d+) 0 R", pdf)
    assert enc
    obj = re.search(rb"\n" + enc.group(1) + rb" 0 obj\s*(<<.*?>>)", pdf, re.S).group(1)
    # AES-256: standard security handler revision 6.
    assert re.search(rb"/R\s*6\b", obj) and re.search(rb"/V\s*5\b", obj)
    # Opens with the password, and the outline (bookmarks) survives.
    from pypdf import PdfReader
    rd = PdfReader(io.BytesIO(pdf))
    assert rd.is_encrypted and rd.decrypt("open sesame")
    assert "SQL injection" in "".join(p.extract_text() or "" for p in rd.pages)
    assert rd.outline
    assert b"/Encrypt" not in _pdf().generate()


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
