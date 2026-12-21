"""The paged PDF engine (WeasyPrint), milestones M0 / M1 / M4 of
docs/report-engine-weasyprint.md: the locked-down URL fetcher, the bounded
render process (cleared environment, memory watchdog, timeout), marking
and content on the golden fixtures, draft / password / metadata, images
through rw-asset, the engine switch, the render slot and the pre-flight
size warning.

These tests need WeasyPrint and its system libraries (Pango, HarfBuzz).
They fail, never skip, when those are missing: CI installs them."""

from __future__ import annotations

import asyncio
import io
import os
import re
import socket
import threading
import time
import uuid
from types import SimpleNamespace

import pytest

from models.report_layout import SectionType
from tests.report_factories import _engagement, _evidence, _finding, _profile, _section, pdf_pages_text


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    """Each test gets its own slot key (the dev stack's Redis is shared)."""
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


def _png(w=320, h=200, color=(200, 30, 30)) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


class _Storage:
    """storage_service stand-in: download_fileobj from a dict."""

    bucket_name = "b"

    def __init__(self, files):
        self.files = files
        store = self

        class _S3:
            def download_fileobj(self, bucket, key, fh):
                if key not in store.files:
                    raise FileNotFoundError(key)
                fh.write(store.files[key])
        self.s3 = _S3()


def _paged(**kw):
    from utils.reports.paged import PagedReportGenerator
    return PagedReportGenerator(**kw)


def _golden(scheme):
    from tests.report_factories import golden_report
    return golden_report(scheme)


def _outline_titles(pdf: bytes) -> list[str]:
    from pypdf import PdfReader
    out = []

    def walk(items):
        for it in items:
            if isinstance(it, list):
                walk(it)
            else:
                out.append(it.title)
    walk(PdfReader(io.BytesIO(pdf)).outline)
    return out


# ── the URL fetcher: nothing but the job's own resources ────────────────────

@pytest.fixture
def listener():
    """A listening socket: any connection the renderer makes is counted."""
    hits = []
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)

    def _accept():
        while True:
            try:
                c, _ = srv.accept()
                hits.append(1)
                c.close()
            except OSError:
                return
    threading.Thread(target=_accept, daemon=True).start()
    yield srv.getsockname()[1], hits
    srv.close()


def test_fetcher_refuses_everything_outside_the_job(listener, tmp_path):
    from weasyprint import HTML
    from utils.reports.paged.fetcher import BASE_URL, JobFetcher
    port, hits = listener
    svg = ('data:image/svg+xml;utf8,<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10">'
           f'<image href="http://127.0.0.1:{port}/in-svg.png" width="10" height="10"/></svg>')
    hostile = f'''<html><head><link rel="stylesheet" href="http://127.0.0.1:{port}/x.css">
<style>@import url(http://127.0.0.1:{port}/i.css); @font-face{{font-family:x;src:url(file:///etc/passwd)}}
body{{background:url(http://127.0.0.1:{port}/bg.png)}}</style></head><body>
<img src="http://127.0.0.1:{port}/a.png"><img src="https://127.0.0.1:{port}/s.png"><img src="file:///etc/passwd">
<img src="/etc/hostname"><img src="{svg}"><object data="file:///etc/shadow"></object><embed src="ftp://127.0.0.1/x">
<img src="rw-asset:not-in-the-job"><img src="rw-font:../../../etc/passwd"><img src="rw-internal:nope">
<a rel="attachment" href="file:///etc/passwd">att</a><link rel="attachment" href="file:///etc/passwd">
<p>still renders</p></body></html>'''
    fetcher = JobFetcher({})
    pdf = HTML(string=hostile, url_fetcher=fetcher, base_url=BASE_URL).write_pdf()
    text = pdf_pages_text(pdf)[0]
    assert not hits, f"{len(hits)} connections made"
    assert "still renders" in text
    assert b"/EmbeddedFile" not in pdf and b"root:" not in pdf
    refused = " ".join(fetcher.refused)
    for needle in ("x.css", "i.css", "bg.png", "a.png", "s.png", "/etc/passwd", "hostname", "data:image/svg",
                   "/etc/shadow", "ftp://", "not-in-the-job", "rw-font:../", "rw-internal:nope"):
        assert needle in refused, needle
    # A bare path reaches the fetcher unresolved (rw-none: has no file
    # system behind it) and is refused like the rest.
    assert "/etc/hostname" in fetcher.refused


def test_fetcher_serves_bundled_fonts_and_job_assets_only(tmp_path):
    from utils.reports.paged.fetcher import JobFetcher
    img = tmp_path / "ev-1.png"
    img.write_bytes(_png())
    f = JobFetcher({"ev-1": str(img)}, internal={"draft.svg": lambda: (b"<svg/>", "image/svg+xml")})
    assert f.fetch("rw-font:LiberationSans-Regular.ttf").read()[:4] in (b"\x00\x01\x00\x00", b"true", b"OTTO")
    assert f.fetch("rw-asset:ev-1").content_type == "image/png"
    assert f.fetch("rw-internal:draft.svg").read() == b"<svg/>"
    for bad in ("rw-font:../fonts/LiberationSans-Regular.ttf", "rw-font:/etc/passwd", "rw-asset:ev-2",
                "rw-asset:../ev-1", "http://example.invalid/x.png", "file:///etc/passwd"):
        with pytest.raises(ValueError):
            f.fetch(bad)


# ── the isolated runner ─────────────────────────────────────────────────────

def _child_env():
    return {"env": dict(os.environ), "oom": open("/proc/self/oom_score_adj").read().strip(), "cwd": os.getcwd()}


def _child_hog(mb):
    blocks = []
    for _ in range(mb // 16):
        blocks.append(bytearray(16 * 1024 * 1024))
        time.sleep(0.02)
    time.sleep(5)
    return len(blocks)


def _child_sleep(s):
    time.sleep(s)
    return "late"


def test_render_process_has_no_credentials_and_is_the_oom_victim(monkeypatch, tmp_path):
    from utils.reports.isolated import Limits, run
    monkeypatch.setenv("JWT_SECRET", "parent-secret")
    out = run(_child_env, (), Limits(timeout_s=30), workdir=str(tmp_path))
    assert "JWT_SECRET" not in out["env"] and "DATABASE_URL" not in out["env"]
    assert "VAULT_ENCRYPTION_KEY" not in out["env"]
    assert set(out["env"]) <= {"PATH"}
    assert out["oom"] == "1000"
    assert out["cwd"] == str(tmp_path)


def test_watchdog_stops_a_render_over_the_memory_ceiling():
    from utils.reports.isolated import Limits, RenderError, Stats, run
    stats = Stats()
    with pytest.raises(RenderError) as exc:
        run(_child_hog, (600,), Limits(timeout_s=60, max_rss_mb=200), stats=stats,
            too_large_message="too large")
    assert exc.value.kind == "too_large" and exc.value.message == "too large"
    assert stats.peak_rss_mb > 200


def test_timeout_kills_the_render():
    from utils.reports.isolated import Limits, RenderError, run
    t = time.monotonic()
    with pytest.raises(RenderError) as exc:
        run(_child_sleep, (30,), Limits(timeout_s=1.5))
    assert exc.value.kind == "timeout" and time.monotonic() - t < 10


# ── content and marking on the golden fixtures ──────────────────────────────

@pytest.mark.parametrize("scheme, banner, marks", [
    ("ic", "SECRET", {"SQL injection in search": "(S)", "Kerberoastable service account <svc_sql>": "(C)",
                      "Verbose server banner": "(U)"}),
    ("tlp", "TLP:AMBER", {"SQL injection in search": "TLP:AMBER", "Missing HSTS": "TLP:GREEN",
                          "Verbose server banner": "TLP:CLEAR"}),
])
def test_banner_on_every_page_and_portion_marks(scheme, banner, marks):
    pdf = _paged(**_golden(scheme)).generate()
    pages = pdf_pages_text(pdf)
    assert len(pages) >= 5
    for i, text in enumerate(pages, 1):
        assert text.count(banner) >= 2, f"page {i}: banner {banner!r} {text.count(banner)}x"
    body = " ".join(pages)
    for title, mark in marks.items():
        assert re.search(rf"F\d\d\s+{re.escape(mark)}\s+{re.escape(title)}", body), (title, mark)
    # Raw HTML in author text prints as text, never as markup.
    assert "ACME engaged us for two weeks. <script>alert(1)</script> Key risks" in body
    # Contents, chapter and finding bookmarks carry the marks.
    outline = _outline_titles(pdf)
    for title, mark in marks.items():
        assert any(o.endswith(f"{mark} {title}") and re.match(r"F\d\d", o) for o in outline), (title, outline)
    from pypdf import PdfReader
    assert PdfReader(io.BytesIO(pdf)).metadata.title.startswith(banner + " — ")


def test_unmarked_report_has_no_banner_or_marks():
    body = " ".join(pdf_pages_text(_paged(**_golden("unmarked")).generate()))
    assert "SQL injection in search" in body
    assert not re.search(r"\bSECRET\b|UNCLASSIFIED|TLP:|\((U|C|S|TS)\)", body)


def test_text_only_layout_carries_no_finding_content():
    secret = "Domain admin via unconstrained delegation"
    f = _finding(secret, "CRITICAL", description="the crown jewels",
                 evidence=[_evidence(mime_type="image/png", filename="k1", original_filename="shot.png",
                                     description="proof caption")])
    gen = _paged(engagement=_engagement(), sections=[_section(SectionType.TEXT, "Intro")], findings=[f],
                 testcases=[], storage=_Storage({"k1": _png()}))
    pdf = gen.generate()
    text = " ".join(pdf_pages_text(pdf))
    assert secret not in text and "crown jewels" not in text and "proof caption" not in text
    assert not any(secret in t for t in _outline_titles(pdf))
    from pypdf import PdfReader
    md = PdfReader(io.BytesIO(pdf)).metadata
    assert secret not in (md.title or "") and secret not in (md.subject or "")
    assert b"/Subtype /Image" not in pdf


def test_hostile_title_suffix_and_zones_print_as_text(listener):
    port, hits = listener
    hostile = f'"; }} @import url(http://127.0.0.1:{port}/x.css); <img src=x onerror=alert(1)>'
    f = _finding(f"<b>bold?</b> {hostile}", "HIGH", classification_level="S",
                 classification_suffix=f'//"x" </span><a href="http://127.0.0.1:{port}">',
                 description=f"![x](http://127.0.0.1:{port}/i.png) [link](javascript:alert(1))")
    eng = _engagement(default="U")
    eng.client_name = hostile
    theme = SimpleNamespace(header_left=hostile, footer_center=hostile, show_cover_page=True,
                            cover_title=hostile)
    gen = _paged(engagement=eng, sections=[_section(SectionType.FINDINGS, "Findings")], findings=[f],
                 testcases=[], marking_profile=_profile(), theme=theme)
    pdf = gen.generate()
    text = " ".join(pdf_pages_text(pdf))
    assert not hits, "something was fetched"
    assert "<b>bold?</b>" in text
    assert "@import url(http://127.0.0.1" in text        # the title, as text
    assert "</span><a href=" in text                      # the suffix, as text
    assert "[external image removed]" in text
    assert b"javascript:" not in pdf


def test_draft_watermark_is_outlines_not_text():
    plain = _paged(**_golden("ic"))
    draft = _paged(**_golden("ic"))
    draft.draft = True
    a, b = plain.generate(), draft.generate()
    assert pdf_pages_text(a) == pdf_pages_text(b)
    assert not any("DRAFT" in t for t in pdf_pages_text(b))
    assert len(b) > len(a)


def test_password_encrypts_with_aes_256_and_keeps_the_outline():
    from pypdf import PdfReader
    gen = _paged(**_golden("ic"))
    gen.pdf_password = "open sesame"
    pdf = gen.generate()
    assert pdf_pages_text(pdf) == []                     # needs the password
    enc = re.search(rb"/Encrypt\s+(\d+) 0 R", pdf)
    obj = re.search(rb"\n" + enc.group(1) + rb" 0 obj\s*(<<.*?>>)", pdf, re.S).group(1)
    assert re.search(rb"/R\s*6\b", obj) and re.search(rb"/V\s*5\b", obj)
    rd = PdfReader(io.BytesIO(pdf))
    assert rd.decrypt("wrong") == 0
    rd = PdfReader(io.BytesIO(pdf))
    assert rd.decrypt("open sesame")
    assert "SQL injection in search" in " ".join(p.extract_text() for p in rd.pages)
    assert rd.outline
    # The password never reaches the job directory or the result.
    assert "open sesame" not in repr(gen.result)


def test_page_x_of_y_and_zones_from_the_theme():
    theme = SimpleNamespace(show_page_numbers=True, show_page_x_of_y=True, header_left="LEFT ZONE",
                            footer_center="CENTRE ZONE")
    pages = pdf_pages_text(_paged(**{**_golden("unmarked"), "theme": theme}).generate())
    n = len(pages)
    assert f"Page 2 of {n}" in pages[1] and f"Page {n} of {n}" in pages[-1]
    assert "LEFT ZONE" in pages[1] and "CENTRE ZONE" in pages[1]
    # The cover has no zones.
    assert "LEFT ZONE" not in pages[0] and "Page 1" not in pages[0]


def test_author_headings_are_not_bookmarks_or_chapters():
    f = _finding("Weak TLS", "LOW", description="# Not a chapter\n\nbody\n\n## Nor this")
    sections = [_section(SectionType.FINDINGS, "Findings")]
    pdf = _paged(engagement=_engagement(), sections=sections, findings=[f], testcases=[]).generate()
    outline = _outline_titles(pdf)
    assert not any("Not a chapter" in o or "Nor this" in o for o in outline), outline
    assert any("Weak TLS" in o for o in outline)


# ── images ──────────────────────────────────────────────────────────────────

def test_evidence_and_markdown_images_embed_through_rw_asset(monkeypatch):
    md_id = str(uuid.uuid4())
    f = _finding("Stored XSS", "HIGH", classification_level="S",
                 description=f"Inline: ![shot](/api/markdown-images/{md_id})",
                 evidence=[_evidence(mime_type="image/png", filename="k1", original_filename="one.png",
                                     description="First capture"),
                           _evidence(mime_type="image/png", filename="bad", original_filename="two.png",
                                     description="Not really a PNG"),
                           _evidence(mime_type="application/pdf", filename="k3", original_filename="log.pdf",
                                     description="A log")])
    storage = _Storage({"k1": _png(), "bad": b"\x89PNG not an image", "md": _png(color=(10, 90, 200))})
    gen = _paged(engagement=_engagement(default="U"), sections=[_section(SectionType.FINDINGS, "Findings")],
                 findings=[f], testcases=[], storage=storage,
                 markdown_image_map={md_id: {"storage_key": "md", "content_type": "image/png"}},
                 marking_profile=_profile(image_mark_anchors=["CAPTION", "TOP_LEFT"]))
    pdf = gen.generate()
    text = " ".join(pdf_pages_text(pdf))
    assert gen.result["dropped"] == ["ev-2"] and not gen.result["refused"]
    assert pdf.count(b"/Subtype /Image") >= 2              # the evidence and the inline image
    # Figures are numbered in document order: the inline image in the
    # description is Figure 1, the evidence Figure 2. The caption anchor
    # carries the mark.
    assert "(S) Figure 2. First capture" in text
    assert "Image not available: Not really a PNG" in text
    assert "Attachment: log.pdf (A log)" in text
    assert "[external image removed]" not in text


def test_image_checks_refuse_non_images_and_bombs(tmp_path):
    from PIL import Image
    from utils.reports.paged.assets import check_images
    ok_png = tmp_path / "a.raw"
    ok_png.write_bytes(_png())
    svg = tmp_path / "b.raw"
    svg.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
    bomb = tmp_path / "c.raw"
    Image.new("1", (8000, 8000)).save(bomb, "PNG")          # 64 MP, tiny file
    wide = tmp_path / "d.raw"
    Image.new("RGB", (4000, 100)).save(wide, "PNG")
    ok, dropped = check_images({"a": str(ok_png), "b": str(svg), "c": str(bomb), "d": str(wide)}, str(tmp_path))
    assert set(ok) == {"a", "d"} and set(dropped) == {"b", "c"}
    assert ok["a"].endswith(".png")
    with Image.open(ok["d"]) as im:
        assert im.width == 2400


# ── sanitiser keyword and token whitelist ───────────────────────────────────

def test_sanitiser_image_src_predicate_defaults_to_todays_behaviour():
    from utils.reports.html_sanitize import EXTERNAL_IMAGE_NOTE, sanitise_html
    frag = '<p><img src="rw-asset:ev-1" alt="a"></p>'
    assert EXTERNAL_IMAGE_NOTE in sanitise_html(frag)
    assert 'src="rw-asset:ev-1"' in sanitise_html(frag, image_src=lambda s: s == "rw-asset:ev-1")
    assert EXTERNAL_IMAGE_NOTE in sanitise_html(frag, image_src=lambda s: False)


def test_token_writer_drops_anything_not_on_the_list():
    from utils.reports.paged.style import token_css
    css = token_css({"rw-brand": "#B3202A", "rw-ink": "red;}@import url(http://x)", "--rw-mute": "#123456",
                     "rw-evil": "#FFFFFF", "rw-font-body": "'RW Liberation Sans', 'RW Symbol'",
                     "rw-font-head": "'Comic Sans'", "rw-size": "9.6pt", "rw-leading": "1;}x{",
                     "rw-mark-3": "#00FF00", "rw-mark-x": "#00FF00"})
    assert css == (":root{--rw-brand:#B3202A;--rw-mute:#123456;"
                   "--rw-font-body:'RW Liberation Sans', 'RW Symbol';--rw-size:9.6pt;--rw-mark-3:#00FF00}")


def test_stylesheet_selects_classes_for_structure():
    """Bookmarks, running strings and page breaks hang off our classes; bare
    heading tags are only ever reset (author markdown has headings)."""
    from pathlib import Path
    css_dir = Path(__file__).resolve().parents[1] / "utils" / "reports" / "paged" / "css"
    for path in css_dir.iterdir():
        for rule in re.findall(r"([^{}]+)\{([^{}]*)\}", path.read_text()):
            selector, body = rule
            if re.search(r"bookmark-level\s*:\s*[12]|string-set\s*:\s*rw-|break-before\s*:\s*page", body):
                assert "." in selector or selector.strip().startswith("@"), (path.name, selector)


# ── engine choice ───────────────────────────────────────────────────────────

async def _layout(db, eng):
    from models.report_layout import ReportLayout, ReportSection
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Main")
    db.add(layout)
    await db.flush()
    db.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.FINDINGS,
                         title="Findings", sort_order=0))
    await db.flush()
    return layout


async def _finding_row(db, eng, title, severity, minutes, **kw):
    from datetime import datetime, timedelta
    from tests.factories import _make_finding
    return await _make_finding(db, eng, title=title, severity=severity, status="OPEN",
                               created_at=datetime(2026, 1, 1) + timedelta(minutes=minutes), **kw)


async def test_default_engine_is_weasyprint_and_any_request_may_choose(db_session, make_user, monkeypatch):
    """Stage 3 of 10.1: the new engine is the default; the request's choice is
    honoured for anyone (the router has already checked report_generate); the
    site setting reportlab is the rollback; PDF_ENGINE_FORCE wins both ways."""
    from utils.reports.paged.engine import DEFAULT_ENGINE, resolve_engine, set_site_engine, site_engine
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    admin = await make_user(role="admin")
    assert DEFAULT_ENGINE == "weasyprint"
    assert await site_engine(db_session) == "weasyprint"                 # unset
    assert await resolve_engine(None, db_session) == "weasyprint"
    assert await resolve_engine("reportlab", db_session) == "reportlab"   # the Classic fallback
    assert await resolve_engine("bogus", db_session) == "weasyprint"
    await set_site_engine(db_session, "reportlab", admin.id)              # rollback by setting
    assert await resolve_engine(None, db_session) == "reportlab"
    assert await resolve_engine("weasyprint", db_session) == "weasyprint"
    monkeypatch.setenv("PDF_ENGINE_FORCE", "reportlab")                   # kill switch
    assert await resolve_engine("weasyprint", db_session) == "reportlab"
    await set_site_engine(db_session, "weasyprint", admin.id)
    assert await resolve_engine(None, db_session) == "reportlab"
    monkeypatch.setenv("PDF_ENGINE_FORCE", "weasyprint")                  # ... both ways
    assert await resolve_engine("reportlab", db_session) == "weasyprint"
    monkeypatch.setenv("PDF_ENGINE_FORCE", "nonsense")                    # ignored
    assert await resolve_engine("reportlab", db_session) == "reportlab"


async def test_any_generating_user_may_pick_classic_and_save_records_it(client, db_session, make_user,
                                                                        authenticate_as, monkeypatch):
    from models.finding import Severity
    from tests.factories import _assign, _make_engagement, _make_engagement_role
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    op = await make_user(role="operator")
    eng = await _make_engagement(db_session, name="Paged", client_name="Acme")
    await _assign(db_session, op, eng, await _make_engagement_role(
        db_session, ["engagement_view", "report_generate", "evidence_create"]))
    layout = await _layout(db_session, eng)
    await _finding_row(db_session, eng, "Open redirect", Severity.MEDIUM, 1)
    eng_id, layout_id = eng.id, layout.id
    authenticate_as(op)
    body = {"engagement_id": eng_id, "layout_id": layout_id, "report_format": "pdf"}
    r = await client.post("/reports/generate", json=body)
    assert r.status_code == 200, r.text
    assert r.headers["x-report-engine"] == "weasyprint" and r.content.startswith(b"%PDF")
    assert "Open redirect" in " ".join(pdf_pages_text(r.content))
    r = await client.post("/reports/generate", json={**body, "pdf_engine": "reportlab"})
    assert r.status_code == 200, r.text
    assert r.headers["x-report-engine"] == "reportlab" and r.content.startswith(b"%PDF")
    # Word is unaffected (no engine header).
    r = await client.post("/reports/generate", json={**body, "report_format": "docx", "pdf_engine": "reportlab"})
    assert r.status_code == 200, r.text
    assert "x-report-engine" not in r.headers

    from routers.reports import _generated_report_fields
    import json as _json
    fields = await _generated_report_fields(db_session, eng, _json.dumps(body), "r.pdf")
    assert fields["settings"]["pdf_engine"] == "weasyprint"
    assert fields["settings"]["pdf_engine_requested"] is None
    fields = await _generated_report_fields(db_session, eng, _json.dumps({**body, "pdf_engine": "reportlab"}),
                                            "r.pdf")
    assert fields["settings"]["pdf_engine"] == "reportlab"
    assert fields["settings"]["pdf_engine_requested"] == "reportlab"
    # Forced by the operator: the saved report records the engine actually used.
    monkeypatch.setenv("PDF_ENGINE_FORCE", "weasyprint")
    fields = await _generated_report_fields(db_session, eng, _json.dumps({**body, "pdf_engine": "reportlab"}),
                                            "r.pdf")
    assert fields["settings"]["pdf_engine"] == "weasyprint"
    monkeypatch.delenv("PDF_ENGINE_FORCE")
    # Not a PDF: no engine recorded.
    fields = await _generated_report_fields(db_session, eng, _json.dumps({**body, "report_format": "html"}),
                                            "r.html")
    assert "pdf_engine_requested" not in fields["settings"]


async def test_admin_setting_and_env_force_decide_generation(client, db_session, make_user, authenticate_as,
                                                             monkeypatch):
    from models.finding import Severity
    from tests.factories import _make_engagement
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, name="Rollback", client_name="Acme")
    layout = await _layout(db_session, eng)
    await _finding_row(db_session, eng, "One", Severity.LOW, 1)
    body = {"engagement_id": eng.id, "layout_id": layout.id, "report_format": "pdf"}
    authenticate_as(admin)
    r = await client.get("/admin/settings/report-engine")
    assert r.status_code == 200 and r.json() == {"pdf_engine": "weasyprint", "forced": None}
    r = await client.put("/admin/settings/report-engine", json={"pdf_engine": "reportlab"})
    assert r.status_code == 200 and r.json()["pdf_engine"] == "reportlab"
    r = await client.post("/reports/generate", json=body)
    assert r.headers["x-report-engine"] == "reportlab"
    r = await client.post("/reports/preflight", json={"engagement_id": body["engagement_id"],
                                                      "layout_id": body["layout_id"]})
    assert r.json()["pdf_engine_default"] == "reportlab" and r.json()["pdf_engine_forced"] is False
    r = await client.post("/reports/generate", json={**body, "pdf_engine": "weasyprint"})
    assert r.headers["x-report-engine"] == "weasyprint"
    monkeypatch.setenv("PDF_ENGINE_FORCE", "reportlab")     # the new engine can't be chosen past the switch
    r = await client.post("/reports/generate", json={**body, "pdf_engine": "weasyprint"})
    assert r.headers["x-report-engine"] == "reportlab"
    r = await client.post("/reports/preflight", json={"engagement_id": body["engagement_id"],
                                                      "layout_id": body["layout_id"]})
    assert r.json()["pdf_engine_default"] == "reportlab" and r.json()["pdf_engine_forced"] is True
    r = await client.get("/admin/settings/report-engine")
    assert r.json() == {"pdf_engine": "reportlab", "forced": "reportlab"}


async def test_site_engine_setting_needs_manage_site_settings(client, db_session, make_user, authenticate_as):
    op = await make_user(role="operator")
    authenticate_as(op)
    r = await client.put("/admin/settings/report-engine", json={"pdf_engine": "reportlab"})
    assert r.status_code == 403


async def test_too_large_report_is_refused_with_advice(client, db_session, make_user, authenticate_as,
                                                     monkeypatch):
    from models.finding import Severity
    from tests.factories import _make_engagement
    import utils.reports.paged as paged
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    import utils.reports.isolated as isolated
    # Deterministic: a 1 MB ceiling any child exceeds at once, checked every
    # 5 ms (the default 0.5 s poll can miss a render that finishes sooner,
    # as on a fast CI runner).
    monkeypatch.setattr(paged, "RENDER_MAX_RSS_MB", 1)
    monkeypatch.setattr(isolated, "WATCH_INTERVAL_S", 0.005)
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, name="Big", client_name="Acme")
    layout = await _layout(db_session, eng)
    await _finding_row(db_session, eng, "One", Severity.HIGH, 1)
    eng_id, layout_id = eng.id, layout.id
    authenticate_as(admin)
    r = await client.post("/reports/generate", json={"engagement_id": eng_id, "layout_id": layout_id,
                                                     "report_format": "pdf", "pdf_engine": "weasyprint"})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert "too large to build as one PDF" in detail and "severity filter" in detail


async def test_preflight_warns_near_the_ceiling_only_for_the_new_engine(client, db_session, make_user,
                                                                       authenticate_as, monkeypatch):
    from models.finding import Severity
    from tests.factories import _make_engagement
    import utils.reports.paged as paged
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, name="Pre", client_name="Acme")
    layout = await _layout(db_session, eng)
    for i in range(6):
        await _finding_row(db_session, eng, f"F{i}", Severity.LOW, i, description="d", mitigations="m")
    eng_id, layout_id = eng.id, layout.id
    authenticate_as(admin)
    monkeypatch.setattr(paged, "RENDER_MAX_RSS_MB", 105)     # about 7 pages
    body = {"engagement_id": eng_id, "layout_id": layout_id}
    kinds = lambda r: [w["kind"] for w in r.json()["warnings"]]   # noqa: E731
    r = await client.post("/reports/preflight", json=body)              # the default: the new engine
    assert r.status_code == 200, r.text
    assert "too_large" in kinds(r)
    r = await client.post("/reports/preflight", json={**body, "pdf_engine": "reportlab"})
    assert "too_large" not in kinds(r)


# ── the render slot ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("backend", ["redis", "file"])
async def test_render_slot_is_one_at_a_time(backend, monkeypatch, tmp_path):
    from utils.reports import render_slot as rs
    monkeypatch.setattr(rs, "LOCK_FILE", str(tmp_path / "slot.lock"))
    if backend == "file":
        async def _none():
            return None
        monkeypatch.setattr(rs, "_client", _none)
    else:
        r = await rs._client()
        if r is None:
            pytest.fail("Redis is not reachable for the slot test")
        await r.aclose()
    order = []

    async def job(name, hold):
        async with rs.render_slot(wait_s=10):
            order.append(f"{name}+")
            await asyncio.sleep(hold)
            order.append(f"{name}-")

    await asyncio.gather(job("a", 0.4), job("b", 0.1))
    assert order in (["a+", "a-", "b+", "b-"], ["b+", "b-", "a+", "a-"])

    async def holder(started):
        async with rs.render_slot(wait_s=5):
            started.set()
            await asyncio.sleep(1.2)
    started = asyncio.Event()
    task = asyncio.create_task(holder(started))
    await started.wait()
    with pytest.raises(rs.SlotBusy) as exc:
        async with rs.render_slot(wait_s=0.3):
            pass
    assert "Another report is being built" in str(exc.value)
    await task
    async with rs.render_slot(wait_s=0.3):     # released again
        pass


async def test_busy_slot_answers_503_with_retry_after(client, db_session, make_user, authenticate_as,
                                                      monkeypatch):
    from models.finding import Severity
    from tests.factories import _make_engagement
    from utils.reports import render_slot as rs
    monkeypatch.delenv("PDF_ENGINE_FORCE", raising=False)

    import contextlib

    @contextlib.asynccontextmanager
    async def busy(wait_s=None):
        raise rs.SlotBusy(started_ago=20)
        yield  # pragma: no cover
    monkeypatch.setattr(rs, "render_slot", busy)
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, name="Busy", client_name="Acme")
    layout = await _layout(db_session, eng)
    await _finding_row(db_session, eng, "One", Severity.HIGH, 1)
    eng_id, layout_id = eng.id, layout.id
    authenticate_as(admin)
    r = await client.post("/reports/generate", json={"engagement_id": eng_id, "layout_id": layout_id,
                                                     "report_format": "pdf", "pdf_engine": "weasyprint"})
    assert r.status_code == 503 and r.headers["retry-after"] == "30"
    assert "started 20 s ago" in r.json()["detail"]
