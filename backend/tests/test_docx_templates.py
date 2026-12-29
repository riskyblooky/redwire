"""Customer Word report templates (docxtpl): the context serializer, the
markdown → Word converter, the Jinja sandbox, upload checks, the starter,
the API's permission gates, generation and client-linked ordering."""

from __future__ import annotations

import io
import pickle
import uuid
import zipfile
from types import SimpleNamespace

import pytest
from docx import Document

from models.report_layout import SectionType
from tests.report_factories import _engagement, _evidence, _finding, _profile, _section, _tc

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _template(*paragraphs: str) -> bytes:
    d = Document()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _png(w=200, h=100) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


def _full_doc():
    """A report document where every list the context documents is non-empty."""
    from utils.reports.content import build_report_document
    f1 = _finding("SQL injection", "CRITICAL", description="**desc**", impact="impact", mitigations="fix",
                  steps_to_reproduce="1. a", technical_details="`x`", references="- r",
                  category="Web", cvss_score=9.8, cvss_vector="CVSS:3.1/AV:N",
                  assets=[SimpleNamespace(name="web01", asset_type="HOST")],
                  custom_fields={"ticket": "SEC-1"},
                  evidence=[_evidence(mime_type="image/png", filename="k1", original_filename="a.png"),
                            _evidence()],
                  classification_level="S")
    f2 = _finding("Weak TLS", "LOW")
    parent = _tc("Phish", description="d", steps="s", expected_result="e", actual_result="a", notes="n",
                 is_executed=True, is_successful=True, assets=[SimpleNamespace(name="mail")],
                 findings=[f1], detection_result="detected",
                 evidence=[_evidence(description="Lure sent", original_filename="lure.eml")])
    child = _tc("Payload", parent_id=parent.id)
    cleanup = SimpleNamespace(id=str(uuid.uuid4()), title="Implant", artifact_type="BINARY", status="CLEANED",
                              location="C:\\x", description="d", cleanup_notes="n",
                              assets=[SimpleNamespace(name="ws1")], findings=[f1],
                              classification_level=None, classification_suffix=None)
    sections = [_section(SectionType.TEXT, "Executive Summary"), _section(SectionType.FINDINGS, "Findings"),
                _section(SectionType.TESTCASES, "Tests"), _section(SectionType.CLEANUP_ARTIFACTS, "Cleanup")]
    cf_def = SimpleNamespace(field_key="ticket", label="Ticket", field_type="text")
    eng = _engagement(default="U")
    eng.engagement_type, eng.status, eng.description, eng.scope, eng.objectives = "red_team", "REPORTING", "d", "s", "o"
    eng.start_date = eng.end_date = None
    doc = build_report_document(eng, sections, [f1, f2], [parent, child], [cleanup],
                                marking_profile=_profile(), finding_custom_fields=[cf_def])
    return doc, f1


# ── context serializer ───────────────────────────────────────────────────────

def _walk_plain(value, path="ctx"):
    if isinstance(value, dict):
        for k, v in value.items():
            assert isinstance(k, str), path
            _walk_plain(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _walk_plain(v, f"{path}[{i}]")
    else:
        assert value is None or type(value) in (str, int, float, bool), f"{path} is {type(value).__name__}"


def test_serializer_output_is_plain_data_without_orm_rows():
    from utils.reports.word.context import serialize_report
    doc, f1 = _full_doc()
    ctx = serialize_report(doc, evidence_image_keys={f1.evidence[0].id: "ev:1"})
    _walk_plain(ctx)
    pickle.dumps(ctx)  # it crosses into the render process
    assert ctx["findings"][0]["title"] == "SQL injection"
    assert ctx["findings"][0]["evidence"][0]["image"] == {"$image": "ev:1"}
    assert ctx["findings"][0]["evidence"][1]["image"] is None  # not an image


def test_serializer_matches_the_documented_variables():
    from utils.reports.word.context import serialize_report
    from utils.reports.word.variables import documented_paths, leaf_paths
    doc, f1 = _full_doc()
    ctx = serialize_report(doc, evidence_image_keys={f1.evidence[0].id: "ev:1"})
    assert leaf_paths(ctx) == documented_paths()


def test_sample_context_matches_the_documented_variables():
    from utils.reports.word.variables import documented_paths, leaf_paths, sample_context
    ctx = sample_context()
    _walk_plain(ctx)
    assert leaf_paths(ctx) == documented_paths()


def test_layout_decides_which_lists_are_filled():
    from utils.reports.content import build_report_document
    from utils.reports.word.context import serialize_report
    doc = build_report_document(_engagement(), [_section(SectionType.TEXT, "Intro")], [_finding("F")], [_tc("T")])
    ctx = serialize_report(doc)
    assert ctx["findings"] == [] and ctx["testcases"] == []
    # No finding block: no finding is listed, but the counts are of every
    # finding picked (count-only); test cases no block needs aren't counted.
    assert ctx["counts"]["findings"] == 1 and ctx["counts"]["count_only"] is True
    assert ctx["counts"]["testcases"]["total"] == 0


def test_control_characters_are_stripped():
    from utils.reports.content import build_report_document
    from utils.reports.word.context import serialize_report
    doc = build_report_document(_engagement(), [_section(SectionType.FINDINGS, "F")], [_finding("bad\x00\x0btitle")], [])
    assert serialize_report(doc)["findings"][0]["title"] == "badtitle"


def test_variable_reference_lists_every_entry_with_a_snippet():
    from utils.reports.word.variables import VARIABLES, reference
    ref = reference()
    assert len(ref) >= len(VARIABLES)
    by_path = {r["path"]: r for r in ref}
    assert by_path["findings[].description"]["snippet"] == "{{p f.description }}"
    assert by_path["findings[].title"]["snippet"] == "{{ f.title }}"
    assert by_path["findings"]["snippet"] == "{%p for f in findings %}"


# ── markdown → Word ──────────────────────────────────────────────────────────

def _render_rich(md: str, images=None):
    from utils.reports.word.render import render_docx
    from utils.reports.word.variables import rich
    out = render_docx(_template("{{p body }}"), {"body": rich("d", "D", md)}, images or {})
    return out, Document(io.BytesIO(out))


def test_markdown_headings_and_inline_formatting():
    out, d = _render_rich("# Title\n\nSome **bold**, *italic*, ~~gone~~ and `code`.")
    paras = [p for p in d.paragraphs if p.text]
    assert paras[0].text == "Title" and any(r.bold for r in paras[0].runs)
    runs = {r.text: r for r in paras[1].runs}
    assert runs["bold"].bold and runs["italic"].italic and runs["gone"].font.strike
    assert runs["code"].font.name == "Consolas"


def test_markdown_nested_lists():
    _out, d = _render_rich("1. first\n2. second\n    - nested\n        1. deep\n3. third")
    texts = [(p.text, p.paragraph_format.left_indent) for p in d.paragraphs if p.text]
    assert [t for t, _ in texts] == ["1.\tfirst", "2.\tsecond", "◦\tnested", "1.\tdeep", "3.\tthird"]
    indents = [i for _, i in texts]
    assert indents[0] < indents[2] < indents[3] and indents[0] == indents[4]


def test_markdown_code_block_is_monospace_and_shaded():
    out, d = _render_rich("```\nline 1\n    <tag> & stuff\n```")
    p = next(p for p in d.paragraphs if "line 1" in p.text)
    assert p.text == "line 1\n    <tag> & stuff"
    assert p.runs[0].font.name == "Consolas"
    assert p._p.pPr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}shd") is not None


def test_markdown_table():
    _out, d = _render_rich("| A | B |\n|:--|--:|\n| 1 | **2** |")
    (t,) = d.tables
    assert [[c.text for c in r.cells] for r in t.rows] == [["A", "B"], ["1", "2"]]


def test_markdown_images_embedded_remote_not_fetched():
    md_id = "11111111-2222-3333-4444-555555555555"
    out, d = _render_rich(f"![local](/api/markdown-images/{md_id})\n\n![remote](https://img.example/x.png)",
                          {f"md:{md_id}": _png(4000, 1000)})
    assert len(d.inline_shapes) == 1
    shape = d.inline_shapes[0]
    assert shape.width <= d.sections[0].page_width  # scaled to the page
    rels = zipfile.ZipFile(io.BytesIO(out)).read("word/_rels/document.xml.rels").decode()
    # The remote image is a link, never an embedded or linked picture.
    assert 'TargetMode="External"' in rels and "img.example" in rels
    assert "[image: remote]" in "".join(p.text for p in d.paragraphs)
    import re
    for rel in re.findall(r"<Relationship [^>]*img\.example[^>]*>", rels):
        assert "hyperlink" in rel


def test_markdown_unsafe_link_and_raw_html_are_text():
    out, d = _render_rich("[x](javascript:alert(1)) <script>alert(1)</script>")
    text = "".join(p.text for p in d.paragraphs)
    assert "<script>alert(1)</script>" in text
    assert b"javascript" not in zipfile.ZipFile(io.BytesIO(out)).read("word/_rels/document.xml.rels")


# ── sandbox ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("expr", [
    "{{ ''.__class__.__mro__ }}",
    "{{ body.__init__ }}",
    "{{ body._converter }}",
    "{{ name.format(1) }}",
    "{{ lipsum() }}",
    "{% for i in range(100000) %}x{% endfor %}",
    "{{ 'x' * 100000000 }}",
])
def test_sandbox_blocks(expr):
    from utils.reports.word.render import DocxRenderError, render_docx
    from utils.reports.word.variables import rich
    with pytest.raises(DocxRenderError) as e:
        render_docx(_template(expr), {"body": rich("d", "D", "x"), "name": "abc"}, {})
    assert e.value.kind == "runtime"


def test_values_are_escaped_and_safe_is_disabled():
    from utils.reports.word.render import render_docx
    payload = '</w:t></w:r><w:r><w:t>x</w:t></w:r><w:r><w:t>'
    out = render_docx(_template("A {{ v }}", "B {{ v|safe }}"), {"v": payload}, {})
    paras = [p.text for p in Document(io.BytesIO(out)).paragraphs]
    assert paras == [f"A {payload}", f"B {payload}"]


def test_rich_field_misplaced_is_a_runtime_error():
    from utils.reports.word.render import DocxRenderError, render_docx
    from utils.reports.word.variables import rich
    with pytest.raises(DocxRenderError, match="own"):
        render_docx(_template("inline {{ body }} here"), {"body": rich("d", "D", "x")}, {})


def test_render_is_bounded_in_time():
    from utils.reports.word.render import DocxRenderError, render_isolated
    loop = ("{% for i in range(9999) %}{% for j in range(9999) %}{% for k in range(9999) %}"
            "{% endfor %}{% endfor %}{% endfor %}")
    with pytest.raises(DocxRenderError) as e:
        render_isolated(_template(loop), {}, {}, timeout=3)
    assert e.value.kind == "timeout"


def test_update_fields_on_open_is_set():
    from utils.reports.word.render import render_docx
    out = render_docx(_template("x"), {}, {})
    assert b'w:updateFields w:val="true"' in zipfile.ZipFile(io.BytesIO(out)).read("word/settings.xml")


# ── upload checks ────────────────────────────────────────────────────────────

def _zip(members: dict, compression=zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


def _with(extra: dict, content_types: bytes | None = None) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(_template("x")))
    members = {n: src.read(n) for n in src.namelist()}
    if content_types is not None:
        members["[Content_Types].xml"] = content_types
    members.update(extra)
    return _zip(members)


def test_package_checks_accept_a_docx():
    from utils.reports.word.validate import check_package
    assert check_package(_template("x"), "t.docx", 10**7) == []


@pytest.mark.parametrize("name, data_fn, match", [
    ("t.docm", lambda: _template("x"), "Macro"),
    ("t.docx", lambda: _with({"word/vbaProject.bin": b"x"}), "macros"),
    ("t.docx", lambda: _with({}, _template_types().replace(
        b"document.main+xml", b"document.macroEnabled.main+xml")), "macro"),
    ("t.docx", lambda: b"%PDF-1.7 not a zip", "not a .docx"),
    ("t.pdf", lambda: _template("x"), ".docx"),
    ("t.docx", lambda: _zip({"a.txt": b"x"}), "not a Word document"),
])
def test_package_checks_reject(name, data_fn, match):
    from utils.reports.word.validate import TemplateRejected, check_package
    with pytest.raises(TemplateRejected, match=match):
        check_package(data_fn(), name, 10**7)


def _template_types() -> bytes:
    return zipfile.ZipFile(io.BytesIO(_template("x"))).read("[Content_Types].xml")


def test_package_checks_reject_oversize_and_zip_bombs(monkeypatch):
    import utils.reports.word.validate as v
    with pytest.raises(v.TemplateRejected, match="limit"):
        v.check_package(_template("x"), "t.docx", 100)
    monkeypatch.setattr(v, "MAX_UNCOMPRESSED_BYTES", 1024 * 1024)
    bomb = _with({"word/media/pad.bin": b"\0" * (2 * 1024 * 1024)})
    assert len(bomb) < 100_000  # tiny on the wire
    with pytest.raises(v.TemplateRejected, match="expands"):
        v.check_package(bomb, "t.docx", 10**7)
    monkeypatch.setattr(v, "MAX_MEMBERS", 5)
    with pytest.raises(v.TemplateRejected, match="parts"):
        v.check_package(_template("x"), "t.docx", 10**7)


def test_external_references_are_warnings():
    from utils.reports.word.validate import check_package
    rels = (b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            b'<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            b'attachedTemplate" Target="file:///\\\\share\\t.dotm" TargetMode="External"/></Relationships>')
    warnings = check_package(_with({"word/_rels/settings.xml.rels": rels}), "t.docx", 10**7)
    assert warnings and "attachedTemplate" in warnings[0]
    # Single-quoted attributes are as valid XML and used to slip past the scan.
    single = (b"<?xml version='1.0'?><Relationships><Relationship Id='rId9' Type='x/attachedTemplate' "
              b"Target='file:///share/t.dotm' TargetMode = 'External'/></Relationships>")
    warnings = check_package(_with({"word/_rels/settings.xml.rels": single}), "t.docx", 10**7)
    assert len(warnings) == 1 and "file:///share/t.dotm" in warnings[0] and "attachedTemplate" in warnings[0]


def test_syntax_error_is_rejected_runtime_error_is_a_warning():
    from utils.reports.word.validate import TemplateRejected, validate_template
    with pytest.raises(TemplateRejected, match="syntax"):
        validate_template(_template("{% if %}"))
    result = validate_template(_template("{{ no_such_variable }}"))
    assert not result.ok and "no_such_variable" in result.error


# ── starter ──────────────────────────────────────────────────────────────────

def test_starter_validates_and_renders():
    from utils.reports.word.generator import DocxReportGenerator, starter_template_bytes
    from utils.reports.word.validate import check_package, validate_template
    data = starter_template_bytes()
    assert check_package(data, "starter.docx", 20 * 1024 * 1024) == []
    result = validate_template(data)
    assert result.ok, result.error

    doc, f1 = _full_doc()
    png = _png()
    storage = SimpleNamespace(bucket_name="b", s3=SimpleNamespace(
        download_fileobj=lambda bucket, key, buf: buf.write(png)))
    gen = DocxReportGenerator(_engagement(default="U"), [s.src for s in doc.sections],
                              [f.src for f in doc.findings], [t.src for t in doc.testcases],
                              [c.src for c in doc.cleanup], storage=storage, marking_profile=_profile(),
                              layout_name="L")
    out = gen.generate()
    d = Document(io.BytesIO(out))
    text = "\n".join(p.text for p in d.paragraphs)
    assert "SQL injection" in text and "Weak TLS" in text
    assert "Executive Summary" in text
    # The image evidence, and the figures of the risk overview and attack
    # graph a layout of old sections implies (each with its alt text).
    alts = [s._inline.docPr.get("descr") for s in d.inline_shapes]
    assert len(alts) == 4 and alts.count(None) == 1
    assert any(a and a.startswith("2 findings") for a in alts)
    assert any(a and a.startswith("Attack path:") for a in alts)
    table_text = " ".join(c.text for t in d.tables for r in t.rows for c in r.cells)
    assert "Phish" in table_text and "Implant" in table_text and "Critical" in table_text


# ── API ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def mem_storage(monkeypatch):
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


def _files(data: bytes, name="t.docx"):
    return {"file": (name, data, DOCX_MIME)}


async def _user_with(db, make_user, *perms):
    from tests.factories import _grant
    u = await make_user(role="operator")
    if perms:
        await _grant(db, u, *perms)
    return u


async def test_permission_gates(client, db_session, make_user, authenticate_as, mem_storage):
    # The same gates as report themes and layout templates: any signed-in
    # user reads the library; managing needs manage_report_layout_templates.
    manager = await _user_with(db_session, make_user, "manage_report_layout_templates")
    viewer = await _user_with(db_session, make_user)

    authenticate_as(manager)
    up = await client.post("/report-docx-templates", data={"name": "Corp"}, files=_files(_template("{{ report.title }}")))
    assert up.status_code == 201, up.text
    tid = up.json()["id"]
    assert up.json()["validation_status"] == "ok"

    authenticate_as(viewer)
    assert (await client.get("/report-docx-templates")).status_code == 200
    assert (await client.get(f"/report-docx-templates/{tid}")).status_code == 200
    dl = await client.get(f"/report-docx-templates/{tid}/download")
    assert dl.status_code == 200 and dl.headers["content-type"] == DOCX_MIME
    assert "attachment" in dl.headers["content-disposition"]
    assert (await client.get("/report-docx-templates/variables")).status_code == 200
    assert (await client.get("/report-docx-templates/starter")).status_code == 200
    assert (await client.post("/report-docx-templates", data={"name": "x"},
                              files=_files(_template("x")))).status_code == 403
    assert (await client.put(f"/report-docx-templates/{tid}", json={"name": "y"})).status_code == 403
    assert (await client.delete(f"/report-docx-templates/{tid}")).status_code == 403
    assert (await client.post(f"/report-docx-templates/{tid}/validate")).status_code == 403

    authenticate_as(await _user_with(db_session, make_user, "template_view"))  # not a manage gate
    assert (await client.put(f"/report-docx-templates/{tid}", json={"name": "y"})).status_code == 403

    authenticate_as(manager)
    assert (await client.delete(f"/report-docx-templates/{tid}")).status_code == 204
    assert (await client.get(f"/report-docx-templates/{tid}")).status_code == 404


async def test_upload_rejections_and_warnings(client, db_session, make_user, authenticate_as, mem_storage):
    authenticate_as(await make_user(role="admin"))
    bad = await client.post("/report-docx-templates", data={"name": "x"}, files=_files(_template("{% for %}")))
    assert bad.status_code == 400 and "syntax" in bad.json()["detail"].lower()
    macro = await client.post("/report-docx-templates", data={"name": "x"},
                              files=_files(_template("x"), "t.docm"))
    assert macro.status_code == 400
    warn = await client.post("/report-docx-templates", data={"name": "w"}, files=_files(_template("{{ nope }}")))
    assert warn.status_code == 201, warn.text
    assert warn.json()["validation_status"] == "warning" and "nope" in warn.json()["validation_error"]
    # Refused uploads leave nothing in the store; the kept one is there.
    assert len([k for k in mem_storage if k.startswith("report-docx-templates/")]) == 1


async def test_replace_default_and_audit(client, db_session, make_user, authenticate_as, mem_storage):
    from sqlalchemy import select
    from models.discussion import ActivityLog
    authenticate_as(await make_user(role="admin"))
    a = (await client.post("/report-docx-templates", data={"name": "A"}, files=_files(_template("a")))).json()
    b = (await client.post("/report-docx-templates", data={"name": "B"}, files=_files(_template("b")))).json()
    old_key = next(k for k in mem_storage)
    assert (await client.put(f"/report-docx-templates/{a['id']}", json={"is_default": True})).json()["is_default"]
    assert (await client.put(f"/report-docx-templates/{b['id']}", json={"is_default": True})).json()["is_default"]
    assert not (await client.get(f"/report-docx-templates/{a['id']}")).json()["is_default"]
    r = await client.put(f"/report-docx-templates/{a['id']}/file", files=_files(_template("new"), "v2.docx"))
    assert r.status_code == 200 and r.json()["original_filename"] == "v2.docx"
    assert old_key not in mem_storage  # the replaced file is removed after commit
    assert (await client.put(f"/report-docx-templates/{a['id']}", json={"name": None})).status_code == 400
    actions = (await db_session.execute(select(ActivityLog.action).where(
        ActivityLog.resource_type == "report_docx_template"))).scalars().all()
    assert actions.count("uploaded_docx_template") == 2
    assert "updated_docx_template" in actions and "replaced_docx_template" in actions


async def _generate_setup(db_session, make_user, authenticate_as):
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement, _make_finding
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, created_by=admin.id)
    await _make_finding(db_session, eng, title="Kerberoastable service account")
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="L")
    db_session.add(layout)
    await db_session.flush()
    db_session.add(ReportSection(report_layout_id=layout.id, section_type=SectionType.FINDINGS, title="F"))
    await db_session.flush()
    authenticate_as(admin)
    return eng, layout.id


async def test_generate_docx_with_and_without_template(client, db_session, make_user, authenticate_as, mem_storage):
    eng, layout_id = await _generate_setup(db_session, make_user, authenticate_as)
    # Not a draft: a draft copy starts with the draft banner (tested on its own).
    body = {"engagement_id": eng.id, "layout_id": layout_id, "report_format": "docx", "draft": False}

    r = await client.post("/reports/generate", json=body)  # no template, no default → the starter
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == DOCX_MIME
    assert "Kerberoastable service account" in "\n".join(p.text for p in Document(io.BytesIO(r.content)).paragraphs)

    up = await client.post("/report-docx-templates", data={"name": "Mine"},
                           files=_files(_template("CUSTOM {{ engagement.name }}",
                                                  "{%p for f in findings %}", "F: {{ f.title }}", "{%p endfor %}")))
    tid = up.json()["id"]
    r = await client.post("/reports/generate", json={**body, "docx_template_id": tid})
    assert r.status_code == 200, r.text
    paras = [p.text for p in Document(io.BytesIO(r.content)).paragraphs]
    assert paras == [f"CUSTOM {eng.name}", "F: Kerberoastable service account"]

    # The default applies when no id is given.
    await client.put(f"/report-docx-templates/{tid}", json={"is_default": True})
    r = await client.post("/reports/generate", json=body)
    assert Document(io.BytesIO(r.content)).paragraphs[0].text.startswith("CUSTOM")

    assert (await client.post("/reports/generate", json={**body, "docx_template_id": str(uuid.uuid4())})).status_code == 404

    # A template that fails on real data is the author's error (400), not a 500.
    broken = await client.post("/report-docx-templates", data={"name": "Broken"},
                               files=_files(_template("{{ findings[5].title }}")))
    r = await client.post("/reports/generate", json={**body, "docx_template_id": broken.json()["id"]})
    assert r.status_code == 400 and "Broken" in r.json()["detail"]


async def test_unmarked_template_under_a_marking_profile_warns(client, db_session, make_user, authenticate_as,
                                                                mem_storage):
    """A marking profile applies but the Word template prints no marking
    field: the report is unmarked, and the response says so."""
    from models.marking_profile import MarkingProfile, MarkingScheme
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement
    from tests.report_factories import _LEVELS
    from utils.reports.word.validate import template_has_marking_fields
    assert template_has_marking_fields(b"")  # the starter prints them
    assert not template_has_marking_fields(_template("{{ engagement.name }}"))
    assert template_has_marking_fields(_template("{{ marking.banner }}"))
    assert template_has_marking_fields(_template("{%p for f in findings %}", "{{ f.mark }} x", "{%p endfor %}"))

    admin = await make_user(role="admin")
    profile = MarkingProfile(id=str(uuid.uuid4()), name="IC", scheme=MarkingScheme.IC_DOD, levels=_LEVELS)
    db_session.add(profile)
    eng = await _make_engagement(db_session, marking_profile_id=profile.id, default_classification_level="C")
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="L")
    db_session.add(layout)
    await db_session.flush()
    db_session.add(ReportSection(report_layout_id=layout.id, section_type=SectionType.FINDINGS, title="F"))
    await db_session.flush()
    authenticate_as(admin)
    body = {"engagement_id": eng.id, "layout_id": layout.id, "report_format": "docx"}
    r = await client.post("/reports/generate", json=body)  # the starter: marked, no warning
    assert r.status_code == 200, r.text
    assert "x-report-warning" not in r.headers
    tid = (await client.post("/report-docx-templates", data={"name": "Plain"},
                             files=_files(_template("{{ engagement.name }}")))).json()["id"]
    r = await client.post("/reports/generate", json={**body, "docx_template_id": tid})
    assert r.status_code == 200, r.text
    assert "unmarked" in r.headers["x-report-warning"] and "Plain" in r.headers["x-report-warning"]


async def test_template_without_block_bodies_warns(client, db_session, make_user, authenticate_as, mem_storage):
    """A layout with key facts or team (BLOCK sections) and a template that
    prints no ``s.body``: the blocks are left out, and the response names
    them. The starter prints them, with no warning."""
    from models.report_layout import ReportLayout, ReportSection
    from tests.factories import _make_engagement, _make_finding
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, created_by=admin.id)
    await _make_finding(db_session, eng, title="Kerberoastable service account", severity="HIGH")
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="L")
    db_session.add(layout)
    await db_session.flush()
    for i, (kind, stype, title) in enumerate([("findings_summary", SectionType.FINDINGS, "Summary"),
                                              ("key_facts", None, "At a glance"),
                                              ("severity_definitions", None, "Ratings")]):
        db_session.add(ReportSection(report_layout_id=layout.id, section_type=stype, block_type=kind,
                                     title=title, sort_order=i))
    await db_session.flush()
    authenticate_as(admin)
    body = {"engagement_id": eng.id, "layout_id": layout.id, "report_format": "docx", "draft": False}
    r = await client.post("/reports/generate", json=body)
    assert r.status_code == 200, r.text
    assert "block bodies" not in r.headers.get("x-report-warning", "")
    d = Document(io.BytesIO(r.content))
    text = " ".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for row in t.rows for c in row.cells])
    assert "At a glance" in text and "Ratings" in text and "Informational" in text

    tid = (await client.post("/report-docx-templates", data={"name": "Old"},
                             files=_files(_template("{%p for s in sections %}", "{{ s.title }}",
                                                    "{%p endfor %}")))).json()["id"]
    r = await client.post("/reports/generate", json={**body, "docx_template_id": tid})
    assert r.status_code == 200, r.text
    warning = r.headers["x-report-warning"]
    assert "Old" in warning and "At a glance" in warning and "Ratings" in warning and "s.body" in warning


async def test_save_docx_report_to_engagement(client, db_session, make_user, authenticate_as, mem_storage):
    from sqlalchemy import select
    from models.evidence import Evidence
    eng, _layout = await _generate_setup(db_session, make_user, authenticate_as)
    r = await client.post("/reports/save-to-engagement", data={"engagement_id": eng.id, "filename": "Report.docx"},
                          files={"file": ("Report.docx", _template("x"), "application/octet-stream")})
    assert r.status_code == 201, r.text
    ev = (await db_session.execute(select(Evidence).where(Evidence.id == r.json()["id"]))).scalar_one()
    assert ev.mime_type == DOCX_MIME


async def test_list_for_engagement_puts_client_templates_first(client, db_session, make_user, authenticate_as,
                                                               mem_storage):
    import datetime as dt
    from models.client import Client
    from models.report_docx_template import ReportDocxTemplate
    from tests.factories import _assign, _make_engagement, _make_engagement_role
    acme = Client(id=str(uuid.uuid4()), name="ACME")
    other = Client(id=str(uuid.uuid4()), name="Other")
    db_session.add_all([acme, other])
    await db_session.flush()
    eng = await _make_engagement(db_session, client_id=acme.id)
    now = dt.datetime(2026, 12, 1)

    def tpl(name, client_id, age):
        return ReportDocxTemplate(id=str(uuid.uuid4()), name=name, client_id=client_id, storage_key=f"k/{name}",
                                  original_filename=f"{name}.docx", file_size=1, sha256="0" * 64,
                                  created_at=now - dt.timedelta(days=age), updated_at=now - dt.timedelta(days=age))
    db_session.add_all([tpl("A generic", None, 1), tpl("B acme old", acme.id, 9), tpl("C acme new", acme.id, 2),
                        tpl("D other", other.id, 0)])
    await db_session.flush()

    # An operator who can generate this engagement's reports (no client grant:
    # the engagement names its own client, so its link shows; others don't).
    op = await make_user(role="operator")
    await _assign(db_session, op, eng, await _make_engagement_role(db_session, ["engagement_view", "report_generate"]))
    authenticate_as(op)
    r = await client.get("/report-docx-templates", params={"engagement_id": eng.id})
    assert r.status_code == 200, r.text
    rows = [(t["name"], t["client_linked"]) for t in r.json() if t["name"][1:2] == " "]
    # Another client's template isn't listed at all to a non-manager.
    assert rows == [("C acme new", True), ("B acme old", True), ("A generic", False)]
    assert r.json()[0]["client_name"] == "ACME"
    # The engagement listing needs report_generate there.
    viewer_only = await make_user(role="operator")
    await _assign(db_session, viewer_only, eng, await _make_engagement_role(db_session, ["engagement_view"]))
    authenticate_as(viewer_only)
    assert (await client.get("/report-docx-templates", params={"engagement_id": eng.id})).status_code == 403

    authenticate_as(await make_user(role="admin"))
    only = await client.get("/report-docx-templates", params={"client_id": acme.id})
    assert {t["name"] for t in only.json()} == {"B acme old", "C acme new"}


async def test_client_link_hidden_from_readers_who_cannot_see_the_client(client, db_session, make_user,
                                                                         authenticate_as, mem_storage):
    """S2: a template linked to a client follows the clients rule. A reader
    without access to the client gets neither its id nor its name, can't
    filter by it, and a manager without access can't link to it or clear
    the link by sending the null they were shown."""
    from models.associations import ClientUserAccess
    from models.client import Client
    from models.report_docx_template import ReportDocxTemplate
    secret = Client(id=str(uuid.uuid4()), name="Secret Corp")
    mine = Client(id=str(uuid.uuid4()), name="Mine Inc")
    db_session.add_all([secret, mine])
    await db_session.flush()
    row = ReportDocxTemplate(id=str(uuid.uuid4()), name="Linked", client_id=secret.id, storage_key="k/linked",
                             original_filename="linked.docx", file_size=1, sha256="0" * 64)
    db_session.add(row)
    manager = await _user_with(db_session, make_user, "manage_report_layout_templates")
    db_session.add(ClientUserAccess(client_id=mine.id, user_id=manager.id))
    await db_session.flush()

    # A plain reader doesn't see the template at all (it carries the
    # client's name and letterhead).
    authenticate_as(await _user_with(db_session, make_user))
    assert row.id not in {x["id"] for x in (await client.get("/report-docx-templates")).json()}
    assert (await client.get(f"/report-docx-templates/{row.id}")).status_code == 404
    assert (await client.get("/report-docx-templates", params={"client_id": secret.id})).json() == []

    # A template manager sees it, without the client.
    authenticate_as(manager)
    listed = (await client.get("/report-docx-templates")).json()
    t = next(x for x in listed if x["id"] == row.id)
    assert t["client_id"] is None and t["client_name"] is None and t["client_hidden"] is True
    assert "Secret Corp" not in (await client.get(f"/report-docx-templates/{row.id}")).text

    authenticate_as(manager)
    r = await client.put(f"/report-docx-templates/{row.id}", json={"name": "Linked", "client_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["client_hidden"] is True
    await db_session.refresh(row)
    assert row.client_id == secret.id  # kept: the null was what the form showed
    up = await client.post("/report-docx-templates", data={"name": "x", "client_id": secret.id},
                           files=_files(_template("x")))
    assert up.status_code == 400 and "Client not found" in up.text
    r = await client.put(f"/report-docx-templates/{row.id}", json={"client_id": mine.id})
    assert r.status_code == 200 and r.json()["client_name"] == "Mine Inc"

    authenticate_as(await make_user(role="admin"))
    r = await client.get(f"/report-docx-templates/{row.id}")
    assert r.json()["client_name"] == "Mine Inc" and r.json()["client_hidden"] is False


def test_external_reference_scan_is_linear():
    """S3: the .rels scan used to be quadratic (a pattern rescanning to the
    end of the part from every unclosed <Relationship). Adversarial parts
    must be checked quickly, and the scan still finds real references."""
    import time
    from utils.reports.word.validate import check_package
    payloads = [
        b"<Relationship " * 60_000,                              # no closing '>'
        b'<Relationship TargetMode="External" ' * 30_000,        # ditto, with the attribute
        b"TargetMode<" * 100_000,
        b'<Relationship TargetMode="External" Type="' * 30_000 + b">",  # one huge tag
    ]
    for payload in payloads:
        data = _with({"word/_rels/settings.xml.rels": payload})
        started = time.monotonic()
        check_package(data, "t.docx", 10**8)
        assert time.monotonic() - started < 1.0, payload[:40]
    rels = (b'<Relationships><Relationship Id="r1" Type="x/hyperlink" Target="https://a" TargetMode="External"/>'
            b'<x TargetMode <Relationship Id="r2" Type="x/image" Target="//share/p.png" TargetMode="External"/>'
            b'</Relationships>')
    warnings = check_package(_with({"word/_rels/document.xml.rels": rels}), "t.docx", 10**7)
    assert len(warnings) == 1 and "(image): //share/p.png" in warnings[0]


async def test_package_check_runs_off_the_event_loop(client, db_session, make_user, authenticate_as,
                                                     mem_storage, monkeypatch):
    """S3: the package check reads and scans the upload in a worker thread."""
    import threading
    import utils.reports.word.validate as v
    seen = []
    real = v.check_package

    def spy(*a, **kw):
        seen.append(threading.current_thread() is threading.main_thread())
        return real(*a, **kw)
    monkeypatch.setattr(v, "check_package", spy)
    authenticate_as(await _user_with(db_session, make_user, "manage_report_layout_templates"))
    up = await client.post("/report-docx-templates", data={"name": "T"}, files=_files(_template("x")))
    assert up.status_code == 201, up.text
    assert (await client.post(f"/report-docx-templates/{up.json()['id']}/validate")).status_code == 200
    assert seen == [False, False]
