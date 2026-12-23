"""Delivering a report: its own reference and version (the theme's only as a
fallback), consistent file names, the file's SHA-256, drafts at issue, the
findings spreadsheet, and the fuller pre-flight checks."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from sqlalchemy import select

from models.discussion import ActivityLog
from models.engagement_report import EngagementReport
from models.finding import Severity
from tests.factories import _make_engagement, _make_finding
from tests.report_factories import _finding, _profile, _section

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture
def mem_storage(monkeypatch):
    """The object store as a dict (report files are saved as evidence)."""
    from utils.storage import storage_service
    store: dict[str, bytes] = {}

    async def upload_file(body, key, content_type=None):
        store[key] = body
        return key

    async def download_file(key):
        return store[key]

    async def delete_file(key):
        store.pop(key, None)
    monkeypatch.setattr(storage_service, "upload_file", upload_file)
    monkeypatch.setattr(storage_service, "download_file", download_file)
    monkeypatch.setattr(storage_service, "delete_file", delete_file)
    return store

T0 = datetime(2026, 1, 1)


async def _layout(db, eng, *kinds, text=""):
    from models.report_layout import ReportLayout, ReportSection, SectionType
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Main")
    db.add(layout)
    await db.flush()
    for i, kind in enumerate(kinds or (SectionType.FINDINGS,)):
        db.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=kind,
                             title=kind.value.title(), sort_order=i,
                             content=text if kind == SectionType.TEXT else None))
    await db.flush()
    return layout


async def _theme(db, **kw):
    from models.report_theme import ReportTheme
    t = ReportTheme(id=str(uuid.uuid4()), name=f"T {uuid.uuid4().hex[:6]}", **kw)
    db.add(t)
    await db.flush()
    return t


async def _finding_row(db, eng, title, severity, minutes, **kw):
    return await _make_finding(db, eng, title=title, severity=severity, status=kw.pop("status", "OPEN"),
                               created_at=T0 + timedelta(minutes=minutes), **kw)


async def _generate(client, eng_id, layout_id, fmt="markdown", **extra):
    return await client.post("/reports/generate", json={
        "engagement_id": eng_id, "layout_id": layout_id, "report_format": fmt, **extra})


def _disposition_name(r) -> str:
    from urllib.parse import unquote
    return unquote(r.headers["content-disposition"].split("filename*=UTF-8''")[1])


# ── reference / version ───────────────────────────────────────────────────

async def test_reference_and_version_come_from_the_report_else_the_theme(client, db_session, make_user,
                                                                       authenticate_as):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, name="Internal Pentest", client_name="Acme Corp")
    layout = await _layout(db_session, eng)
    theme = await _theme(db_session, report_reference="THEME-REF", report_version="9.9")
    await _finding_row(db_session, eng, "One", Severity.HIGH, 1)
    eng_id, layout_id, theme_id = eng.id, layout.id, theme.id
    authenticate_as(admin)

    # Nothing on the request: the theme's (deprecated) values, as before.
    r = await _generate(client, eng_id, layout_id, theme_id=theme_id)
    assert r.status_code == 200, r.text
    assert "**Reference:** THEME-REF" in r.text and "**Version:** 9.9" in r.text
    assert _disposition_name(r) == "Acme-Corp_THEME-REF_v9.9_Internal-Pentest.md"

    # The request's own win, field by field.
    r = await _generate(client, eng_id, layout_id, theme_id=theme_id, reference=" RT-2026-014 ")
    assert "**Reference:** RT-2026-014" in r.text and "**Version:** 9.9" in r.text
    assert "THEME-REF" not in r.text
    r = await _generate(client, eng_id, layout_id, theme_id=theme_id, reference="RT-2026-014", version="1.0")
    assert "**Version:** 1.0" in r.text
    assert _disposition_name(r) == "Acme-Corp_RT-2026-014_v1.0_Internal-Pentest.md"

    # Word: the old variable names carry the report's values.
    from utils.reports.content import build_report_document
    from utils.reports.word.context import serialize_report
    doc = build_report_document(SimpleNamespace(name="E", client_name="C"), [], [], [],
                                theme=SimpleNamespace(report_reference="OLD", report_version="2"))
    doc.use_report_identity("NEW", "")
    ctx = serialize_report(doc, theme=None)
    assert ctx["report"]["ref"] == "NEW" and ctx["report"]["version"] == "2"


async def test_saved_report_records_what_it_printed_and_issue_can_change_it(client, db_session, make_user,
                                                                          authenticate_as, mem_storage):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    theme = await _theme(db_session, report_reference="THEME-REF")
    eng_id, layout_id, theme_id = eng.id, layout.id, theme.id
    authenticate_as(admin)

    settings = {"layout_id": layout_id, "report_format": "pdf", "theme_id": theme_id, "version": "1.0",
                "draft": False}
    r = await client.post("/reports/save-to-engagement",
                          data={"engagement_id": eng_id, "filename": "R.pdf", "settings": json.dumps(settings)},
                          files={"file": ("R.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    rid = r.json()["report_id"]
    rep = (await db_session.execute(select(EngagementReport).where(EngagementReport.id == rid))).scalar_one()
    assert (rep.reference, rep.version) == ("THEME-REF", "1.0")
    assert rep.settings["version"] == "1.0"

    r = await client.post(f"/engagements/{eng_id}/reports/{rid}/issue",
                          json={"reference": "RT-7", "version": " 1.0  final ", "pin": False})
    assert r.status_code == 200, r.text
    body = r.json()["report"]
    assert (body["reference"], body["version"]) == ("RT-7", "1.0 final")


async def test_engagement_report_reference_is_editable(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    eng_id = eng.id
    authenticate_as(admin)
    r = await client.put(f"/engagements/{eng_id}", json={"report_reference": "  RT-1  "})
    assert r.status_code == 200, r.text
    assert r.json()["report_reference"] == "RT-1"
    r = await client.put(f"/engagements/{eng_id}", json={"report_reference": ""})
    assert r.json()["report_reference"] is None


# ── file names ───────────────────────────────────────────────────────────

def test_report_filenames():
    from utils.engagement_reports import report_filename
    eng = SimpleNamespace(name="Internal Pentest", client_name="Acme")
    assert report_filename(eng, "RT-2026-014", "1.0", "pdf") == "Acme_RT-2026-014_v1.0_Internal-Pentest.pdf"
    assert report_filename(eng, "RT-2026-014", None, "docx") == "Acme_RT-2026-014_Internal-Pentest.docx"
    assert report_filename(eng, None, "Draft 2", "html") == "Acme_Draft-2_Internal-Pentest.html"
    # Neither: today's name.
    assert report_filename(eng, None, None, "pdf") == "Report_Internal_Pentest.pdf"
    assert report_filename(eng, None, None, "xlsx", "Findings") == "Findings_Internal_Pentest.xlsx"
    assert report_filename(eng, "R1", "v2", "xlsx", "Findings") == "Acme_R1_v2_Internal-Pentest_Findings.xlsx"
    # Path characters and underscores never leak into a part; the engagement
    # is dropped when it repeats the client.
    weird = SimpleNamespace(name="Acme", client_name="Acme")
    assert report_filename(weird, "../a/b_c", "1", "pdf") == "Acme_a-b-c_v1.pdf"


# ── file hash ─────────────────────────────────────────────────────────────

async def test_hash_recorded_at_save_upload_and_issue(client, db_session, make_user, authenticate_as,
                                                     mem_storage):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    eng_id, layout_id = eng.id, layout.id
    authenticate_as(admin)
    want = hashlib.sha256(PDF).hexdigest()

    r = await client.post("/reports/save-to-engagement", data={
        "engagement_id": eng_id, "filename": "R.pdf",
        "settings": json.dumps({"layout_id": layout_id, "report_format": "pdf", "draft": False})},
        files={"file": ("R.pdf", PDF, "application/pdf")})
    saved = r.json()["report_id"]
    r = await client.post(f"/engagements/{eng_id}/reports/upload", files={"file": ("Out.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    assert r.json()["file_sha256"] == want
    listed = (await client.get(f"/engagements/{eng_id}/reports")).json()["items"]
    assert {x["id"]: x["file_sha256"] for x in listed}[saved] == want

    # An older report (no hash yet): worked out from storage when issued.
    rep = (await db_session.execute(select(EngagementReport).where(EngagementReport.id == saved))).scalar_one()
    rep.file_sha256 = None
    await db_session.flush()
    r = await client.post(f"/engagements/{eng_id}/reports/{saved}/issue", json={"pin": False})
    assert r.status_code == 200, r.text
    assert r.json()["report"]["file_sha256"] == want
    log = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.action == "issued_report", ActivityLog.resource_id == saved))).scalar_one()
    assert f"SHA-256 {want}" in log.details


# ── drafts ────────────────────────────────────────────────────────────────

async def test_issuing_a_draft_needs_confirmation(client, db_session, make_user, authenticate_as, mem_storage):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    eng_id, layout_id = eng.id, layout.id
    authenticate_as(admin)

    async def save(fmt, filename, **st):
        r = await client.post("/reports/save-to-engagement", data={
            "engagement_id": eng_id, "filename": filename,
            "settings": json.dumps({"layout_id": layout_id, "report_format": fmt, **st})},
            files={"file": (filename, PDF, "application/octet-stream")})
        assert r.status_code == 201, r.text
        return r.json()["report_id"]

    draft = await save("pdf", "D.pdf", draft=True)
    reports = {x["id"]: x for x in (await client.get(f"/engagements/{eng_id}/reports")).json()["items"]}
    assert reports[draft]["draft"] is True
    # A watermarked file can't go out as final; it is issued as a draft
    # (the old issue_draft flag still works and means the same).
    r = await client.post(f"/engagements/{eng_id}/reports/{draft}/issue", json={"pin": False, "status": "FINAL"})
    assert r.status_code == 409 and "draft" in r.json()["detail"]
    r = await client.post(f"/engagements/{eng_id}/reports/{draft}/issue", json={"pin": False, "issue_draft": True})
    assert r.status_code == 200, r.text
    assert r.json()["report"]["issue_status"] == "DRAFT"

    # A format the draft option doesn't watermark isn't a draft.
    md = await save("markdown", "R.md", draft=True)
    r = await client.post(f"/engagements/{eng_id}/reports/{md}/issue", json={"pin": False})
    assert r.status_code == 200, r.text
    # Saved before drafts existed: no "draft" in its settings, not a draft.
    old = await save("pdf", "Old.pdf")
    rep = (await db_session.execute(select(EngagementReport).where(EngagementReport.id == old))).scalar_one()
    rep.settings = {k: v for k, v in rep.settings.items() if k != "draft"}
    await db_session.flush()
    r = await client.post(f"/engagements/{eng_id}/reports/{old}/issue", json={"pin": False})
    assert r.status_code == 200, r.text


# ── findings spreadsheet ─────────────────────────────────────────────────

def _sheet(content: bytes):
    from openpyxl import load_workbook
    return load_workbook(io.BytesIO(content)).active


async def test_findings_spreadsheet(client, db_session, make_user, authenticate_as):
    from models.report_layout import SectionType
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, name="Op", client_name="Acme")
    layout = await _layout(db_session, eng)
    text_only = await _layout(db_session, eng, SectionType.TEXT)
    await _finding_row(db_session, eng, "Low one", Severity.LOW, 1, description="**bold** [x](http://e)")
    await _finding_row(db_session, eng, "=HYPERLINK(\"http://evil\")", Severity.CRITICAL, 2, cvss_score=9.8,
                       cvss_vector="CVSS:3.1/AV:N", mitigations="@SUM(A1)", impact="-2+3")
    await _finding_row(db_session, eng, "Withdrawn one", Severity.HIGH, 3, status="WITHDRAWN")
    skipped = await _finding_row(db_session, eng, "Not picked", Severity.MEDIUM, 4)
    eng_id, layout_id, text_id, skipped_id = eng.id, layout.id, text_only.id, skipped.id
    authenticate_as(admin)

    r = await _generate(client, eng_id, layout_id, "xlsx", reference="RT-1", version="2")
    assert r.status_code == 200, r.text
    assert _disposition_name(r) == "Acme_RT-1_v2_Op_Findings.xlsx"
    ws = _sheet(r.content)
    rows = [[c.value for c in row] for row in ws.iter_rows()]
    assert rows[0][:6] == ["Ref", "Title", "Severity", "CVSS score", "Vector", "Status"]
    assert ws.freeze_panes == "B2" and ws.auto_filter.ref.startswith("A1:")
    titles = [row[1] for row in rows[1:]]
    # Severity order, F-numbers as the report prints them, withdrawn left out.
    assert [row[0] for row in rows[1:]] == ["F01", "F02", "F03"]
    assert titles == ["'=HYPERLINK(\"http://evil\")", "Not picked", "Low one"]
    crit = rows[1]
    assert crit[3] == 9.8 and crit[4] == "CVSS:3.1/AV:N" and crit[5] == "Open"
    assert crit[8] == "'-2+3" and crit[9] == "'@SUM(A1)"
    assert all(ws.cell(row=i, column=2).data_type == "s" for i in range(2, 5))
    assert rows[3][7] == "bold x (http://e)"  # markdown as plain text
    assert rows[3][12].date().isoformat() == "2026-01-01"

    # The selection applies.
    from models.finding import Finding
    ids = [f for f in (await db_session.execute(select(Finding.id).where(
        Finding.engagement_id == eng_id, Finding.id != skipped_id))).scalars().all()]
    r = await _generate(client, eng_id, layout_id, "xlsx", finding_ids=ids)
    assert [row[1].value for row in _sheet(r.content).iter_rows(min_row=2)] == [
        "'=HYPERLINK(\"http://evil\")", "Low one"]

    # No Findings section: refused, not an empty file.
    r = await _generate(client, eng_id, text_id, "xlsx")
    assert r.status_code == 400 and "Findings section" in r.json()["detail"]


def test_spreadsheet_banner_and_classification_when_marked():
    from openpyxl import load_workbook
    from models.report_layout import SectionType
    from utils.reports.xlsx_report import XLSXReportGenerator
    eng = SimpleNamespace(name="Op", client_name="ACME", default_classification_level="C",
                          default_classification_suffix=None, ceiling_classification_level=None)
    f = _finding("Secret thing", classification_level="S")
    gen = XLSXReportGenerator(eng, [_section(SectionType.FINDINGS, "Findings")], [f], [],
                              marking_profile=_profile())
    ws = load_workbook(io.BytesIO(gen.generate())).active
    assert ws.cell(row=1, column=1).value == "SECRET"
    assert ws.cell(row=2, column=14).value == "Classification"
    assert ws.cell(row=3, column=14).value == "(S)"
    assert ws.freeze_panes == "B3"


def test_safe_cell_escapes_formula_starts():
    from utils.reports.xlsx_report import safe_cell
    for v in ("=1+1", "+1", "-1", "@x", "\tx", "\rx"):
        assert safe_cell(v) == "'" + v
    assert safe_cell("plain") == "plain"
    assert safe_cell("a\x00b\x07c") == "abc"


# ── pre-flight ────────────────────────────────────────────────────────────

async def test_preflight_images_excluded_mentions_and_secrets(client, db_session, make_user, authenticate_as,
                                                             mem_storage, monkeypatch):
    from models.evidence import Evidence
    from models.markdown_image import MarkdownImage
    from models.report_layout import SectionType
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    gone = await _finding_row(db_session, eng, "Gone one", Severity.LOW, 9, status="WITHDRAWN", report_number=7)
    text = f"See F07 and [the other](/findings/{gone.id}). Nothing about F99."
    layout = await _layout(db_session, eng, SectionType.TEXT, SectionType.FINDINGS, text=text)
    img = MarkdownImage(id=str(uuid.uuid4()), storage_key="md/there.png", engagement_id=eng.id,
                        content_type="image/png", scope="engagement", size_bytes=3)
    lost = MarkdownImage(id=str(uuid.uuid4()), storage_key="md/lost.png", engagement_id=eng.id,
                         content_type="image/png", scope="engagement", size_bytes=3)
    db_session.add_all([img, lost])
    secret = "AKIAIOSFODNN7ABCDEFG"
    pw = "Summer2024!xyz"
    f = await _finding_row(db_session, eng, "Kept", Severity.HIGH, 1, description=(
        f"![a](/api/markdown-images/{img.id}) ![b](/api/markdown-images/{lost.id}) "
        f"![c](/api/markdown-images/{uuid.uuid4()}) ![d](https://example.com/x.png) key {secret}"),
        mitigations=f"Rotate. password={pw}; pwd=******")
    db_session.add(Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, finding_id=f.id, filename="ev/missing.png",
                            original_filename="shot.png", file_path="ev/missing.png", file_size=1,
                            mime_type="image/png", include_in_report=True,
                            description="token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop"))
    await db_session.flush()
    mem_storage["md/there.png"] = b"png"
    eng_id, layout_id, f_id, gone_id = eng.id, layout.id, f.id, gone.id

    async def head_object(key):
        return {"size": 1} if key in mem_storage else None
    from utils.storage import storage_service
    monkeypatch.setattr(storage_service, "head_object", head_object)
    authenticate_as(admin)
    r = await client.post("/reports/preflight", json={"engagement_id": eng_id, "layout_id": layout_id})
    assert r.status_code == 200, r.text
    warnings = r.json()["warnings"]
    by_kind: dict = {}
    for w in warnings:
        by_kind.setdefault(w["kind"], []).append(w)

    images = by_kind["missing_image"]
    assert len(images) == 4  # lost file, unknown image, outside image, missing evidence file
    assert any("missing from storage" in w["message"] and w["field"] == "Description" for w in images)
    assert any("no longer exists" in w["message"] for w in images)
    assert any("outside RedWire" in w["message"] for w in images)
    assert any(w["evidence_id"] and "shot.png" in w["message"] for w in images)

    excluded = by_kind["excluded_reference"]
    assert len(excluded) == 1 and excluded[0]["section_id"]  # F07 and the link: the same finding, once
    assert "F07" in excluded[0]["message"] and "Gone one" in excluded[0]["message"]

    secrets = by_kind["possible_secret"]
    kinds = {(w["field"], w["message"].split("possible unredacted ")[1].split(" in ")[0]) for w in secrets}
    assert kinds == {("Description", "AWS access key"), ("Remediation", "password"), ("Evidence caption", "JWT")}
    assert all(w["finding_id"] == f_id for w in secrets)
    # Never the secret itself.
    assert secret not in r.text and pw not in r.text and "abcdefghijklmnop" not in r.text
    assert pw[:4] not in r.text  # a password shows no characters at all
    assert gone_id not in r.text
