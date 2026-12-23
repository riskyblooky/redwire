"""Report text that maintains itself (docs/report-engine-weasyprint.md M8):
variables in report text (9.4), finding and figure mentions (7.3) and the
content library (9.5).

- the resolver: whitelist only, one pass, values escaped, unknown / empty
  printed as nothing in the document (as typed in the author's preview),
  dotted names; values equal to the Word context's; counts
  of what the document holds (the disclosure rule); re-resolved when the
  report's reference is set; cover and zones;
- mentions: current and frozen references in every format, excluded
  targets, figures numbered as the PDF numbers them, the ``rw:`` link
  abuse cases the sanitiser must refuse;
- pre-flight items (unknown_variable, excluded_reference);
- the library API: CRUD, permissions, delete copying the text into linked
  layout and template blocks, system items, seeding; mention targets;
  engagement import remapping mentions.
"""
from __future__ import annotations

import io
import re
import uuid
from types import SimpleNamespace

import pytest

from models.report_layout import SectionType
from tests.report_factories import _engagement, _evidence, _finding, _payload, _section, _tc, pdf_pages_text


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


def _blk(kind, title="", content="", options=None, ref=None):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=None, title=title,
                           content=content, options=options, content_ref_id=ref, page_break_before=False,
                           classification_level=None, classification_suffix=None, sort_order=0)


def _eng(**over):
    e = _engagement()
    e.engagement_type, e.status = "red_team", "IN_PROGRESS"
    e.start_date = e.end_date = None
    e.last_report_number = None
    for k, v in over.items():
        setattr(e, k, v)
    return e


def _doc(sections, findings=(), testcases=(), **kw):
    from utils.reports.content import build_report_document
    return build_report_document(kw.pop("engagement", None) or _eng(), sections, list(findings), list(testcases),
                                 **kw)


def _png(w=120, h=80) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, "PNG")
    return buf.getvalue()


class _Storage:
    bucket_name = "b"

    def __init__(self, files):
        store = self
        self.files = files

        class _S3:
            def download_fileobj(self, bucket, key, fh):
                fh.write(store.files[key])
        self.s3 = _S3()


# ── the resolver ────────────────────────────────────────────────────────────

def test_resolver_whitelist_one_pass_and_unknown_left_as_typed():
    from utils.reports import variables as v
    values = {"engagement.name": "{{ client.name }}", "client.name": "ACME", "counts.testcases.total": "12"}
    r = v.resolve("A {{ engagement.name }} B {{ 7*7 }} C {{ config }} D {{ ''.__class__ }} "
                  "E {{ counts.testcases.total }} F {{ counts.testcases.total.x }}", values)
    # The value's own {{ … }} is data: never expanded again.
    assert "A \\{\\{ client.name \\}\\}" not in r.text
    assert "{{ client.name }}" in r.text.replace("\\", "") and "ACME" not in r.text
    assert "{{ 7*7 }}" in r.text and "{{ config }}" in r.text and "{{ ''.__class__ }}" in r.text
    assert "E 12 F {{ counts.testcases.total.x }}" in r.text
    assert set(r.unknown) == {"7*7", "config", "''.__class__", "counts.testcases.total.x"}


def test_resolver_escapes_values_and_leaves_empty_ones_as_typed():
    from utils.reports import variables as v
    r = v.resolve("Client: {{ client.name }}. From {{ engagement.start_date }}.",
                  {"client.name": "**ACME** <img src=x onerror=alert(1)> [x](javascript:1)",
                   "engagement.start_date": None})
    assert "\\*\\*ACME\\*\\* &lt;img src=x onerror=alert(1)&gt; \\[x\\](javascript:1)" in r.text
    assert "{{ engagement.start_date }}" in r.text and r.unavailable == ["engagement.start_date"]
    # Rendered, the value is text: no tag, no link.
    from utils.reports import richtext
    html = richtext.render(r.text)
    assert "<img" not in html and "<strong>" not in html and "href" not in html


def test_template_variables_keep_their_own_whitelist():
    from utils.template_variables import resolve_text
    r = resolve_text("{{ counts.findings }} {{ engagement.name }}", {"engagement.name": "Op"}, rich=True)
    assert r.text == "{{ counts.findings }} Op" and r.unknown == ["counts.findings"]


def test_every_report_variable_is_a_word_variable_with_the_same_value():
    from utils.reports import variables as v
    from utils.reports.word.context import serialize_report
    from utils.reports.word.variables import documented_paths
    assert v.NAMES <= documented_paths()
    f1 = _finding("A", "CRITICAL", status="OPEN")
    f2 = _finding("B", "LOW", status="CLOSED")
    doc = _doc([_section(SectionType.TEXT, "Intro"), _section(SectionType.FINDINGS, "F"),
                _section(SectionType.TESTCASES, "T")], [f1, f2], [_tc("t", is_executed=True, is_successful=True)])
    ctx = serialize_report(doc)
    vals = doc.variable_values
    assert vals["counts.critical"] == str(ctx["counts"]["severity"]["CRITICAL"]) == "1"
    assert vals["counts.low"] == "1" and vals["counts.findings"] == "2"
    assert vals["counts.open"] == str(ctx["counts"]["status_group"]["open"])
    assert vals["counts.testcases.total"] == "1" and vals["counts.testcases.passed"] == "1"
    assert vals["engagement.name"] == ctx["engagement"]["name"] and vals["report.date"] == ctx["report"]["date"]


def test_counts_are_of_what_the_document_holds():
    low = _finding("Low one", "LOW")
    crit = _finding("Crit one", "CRITICAL")
    text = _blk("text", "Summary", "{{ counts.findings }} findings, {{ counts.critical }} critical, "
                                   "{{ counts.low }} low, {{ counts.testcases.total }} tests.")
    details = _blk("finding_details", "F", options={"severities": ["CRITICAL"]})
    doc = _doc([text, details], [low, crit], [_tc("left out")])
    # The low finding is in no finding block, and no block needs test cases.
    assert doc.blocks[0].content == "1 findings, 1 critical, 0 low, 0 tests."


def test_title_subtitle_and_reference_are_resolved_and_re_resolved():
    theme = SimpleNamespace(cover_title="{{ engagement.name }} assessment", cover_subtitle="For {{ client.name }}",
                            report_reference=None, report_version=None)
    client = SimpleNamespace(name="ACME Ltd", contact_name="")
    doc = _doc([_blk("text", "T", "Ref {{ report.ref }} for {{ report.title }}; contact {{ client.contact_name }}")],
               theme=theme, client=client)
    assert doc.title == "Op assessment" and doc.subtitle == "For ACME Ltd"
    # No value yet: nothing in the document, listed for pre-flight.
    assert doc.blocks[0].content == "Ref  for Op assessment; contact "
    issue = doc.variable_issues[0]
    assert issue["section_id"] == doc.blocks[0].section_id
    assert set(issue["unavailable"]) == {"report.ref", "client.contact_name"}
    doc.use_report_identity("RT-9", "1.0")
    assert doc.blocks[0].content.startswith("Ref RT-9 for Op assessment")
    assert doc.sections[0].content == doc.blocks[0].content
    assert doc.resolve_plain("{{ report.ref }} v{{ report.version }} {{ nope }}") == "RT-9 v1.0 "
    # The author's preview keeps what could not be filled in as typed.
    doc.show_unresolved = True
    doc.resolve_variables()
    assert doc.blocks[0].content == "Ref RT-9 for Op assessment; contact {{ client.contact_name }}"
    assert doc.resolve_plain("v{{ report.version }} {{ nope }}") == "v1.0 {{ nope }}"


def test_library_text_takes_variables_too():
    item = "Prepared for {{ engagement.client }}."
    doc = _doc([_blk("text", "Lib", "", ref="lib-1")], content_items={"lib-1": item})
    assert doc.blocks[0].content == "Prepared for ACME."


def test_zones_are_resolved_in_the_paged_job(tmp_path):
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.paged.job import build_job
    theme = SimpleNamespace(header_left="{{ engagement.name }} · {{ report.ref }}", footer_center="{{ bad }}")
    gen = PagedReportGenerator(_eng(), [_blk("text", "T", "x")], [], [], theme=theme)
    gen.doc.use_report_identity("RT-1", None)
    zones = build_job(gen, str(tmp_path))["paged"]["theme"]["zones"]
    assert zones["hl"] == "Op · RT-1" and zones["fc"] == ""


# ── mentions ────────────────────────────────────────────────────────────────

def _mention_fixture(frozen=None):
    crit = _finding("SQL injection", "CRITICAL", report_number=frozen,
                    evidence=[_evidence(mime_type="image/png", filename="k1", original_filename="a.png",
                                        description="Login page")])
    high = _finding("Weak TLS", "HIGH", description=f"See [F99](rw:finding/{crit.id}).")
    low = _finding("Left out", "LOW")
    ev = crit.evidence[0]
    text = _blk("text", "Summary",
                f"Worst is [F77](rw:finding/{crit.id}), then [x](rw:finding/{high.id}); "
                f"see [Figure 9](rw:figure/{ev.id}). Not here: [F05](rw:finding/{low.id}).")
    details = _blk("finding_details", "Findings", options={"severities": ["CRITICAL", "HIGH"], "layout": "flow"})
    return [text, details], [crit, high, low], ev


def test_content_model_prints_current_labels_and_excludes_what_is_left_out():
    sections, findings, ev = _mention_fixture()
    doc = _doc(sections, findings)
    crit, high, low = findings
    text = doc.blocks[0].content
    assert f"[F01](rw:finding/{crit.id})" in text and f"[F02](rw:finding/{high.id})" in text
    assert f"(rw:figure/{ev.id})" in text and "“Login page” (F01)" in text
    assert "\\[finding not in this report\\]" in text and low.id not in text
    # Finding fields too.
    assert doc.findings[1].fields[0].markdown == f"See [F01](rw:finding/{crit.id})."


def test_a_previewed_block_sees_what_the_whole_layout_holds():
    # The block preview prints one block, but its mentions and counts are the report's.
    sections, findings, _ = _mention_fixture()
    text = sections[0]
    text.content += " {{ counts.findings }} findings."
    doc = _doc([text], findings, context_sections=sections)
    assert f"[F01](rw:finding/{findings[0].id})" in doc.blocks[0].content
    assert doc.blocks[0].content.endswith(" 2 findings.")
    alone = _doc([text], findings)
    # Alone, the layout has no finding block: no finding is in it (mentions
    # say so), but counts are of every finding picked (M9's counting rule).
    assert "\\[finding not in this report\\]" in alone.blocks[0].content and alone.blocks[0].content.endswith(" 3 findings.")


def test_a_frozen_number_is_what_a_mention_prints():
    sections, findings, _ = _mention_fixture(frozen=7)
    doc = _doc(sections, findings, engagement=_eng(last_report_number=7))
    assert f"[F07](rw:finding/{findings[0].id})" in doc.blocks[0].content
    assert f"[F08](rw:finding/{findings[1].id})" in doc.blocks[0].content


def test_paged_mentions_link_to_the_finding_and_number_figures(tmp_path):
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.paged.assets import check_images
    from utils.reports.paged.job import build_job
    from utils.reports.paged.worker import build_html
    sections, findings, ev = _mention_fixture()
    gen = PagedReportGenerator(_eng(), sections, findings, [], storage=_Storage({"k1": _png()}))
    job = build_job(gen, str(tmp_path))
    checked, dropped = check_images(job["assets"], str(tmp_path))
    html, view = build_html(job, checked, dropped, str(tmp_path))
    assert '<a class="rw-xref" href="#F01">F01</a>' in html and '<a class="rw-xref" href="#F02">F02</a>' in html
    assert 'id="F01"' in html and 'id="F02"' in html                 # the targets exist
    # The mention comes before the figure and still gets its number.
    assert '<a class="rw-xref" href="#fig-1">Figure 1</a>' in html and 'id="fig-1"' in html
    assert "Figure 1.</span> Login page" in html
    assert "[finding not in this report]" in html
    assert "rw:" not in html and "\ue000" not in html


def test_paged_pdf_has_a_working_internal_link():
    from pypdf import PdfReader
    from utils.reports.paged import PagedReportGenerator
    sections, findings, _ = _mention_fixture()
    gen = PagedReportGenerator(_eng(), sections, findings, [], storage=_Storage({"k1": _png()}))
    pdf = gen.generate()
    reader = PdfReader(io.BytesIO(pdf))
    pages = pdf_pages_text(pdf)
    target_page = next(i for i, p in enumerate(pages) if "F01 SQL injection" in p and "CRITICALITY" in p)
    links = []
    for i, page in enumerate(reader.pages):
        for a in page.get("/Annots") or []:
            a = a.get_object()
            if a.get("/Subtype") == "/Link" and a.get("/Dest") is not None:
                links.append((i, a["/Dest"]))
            elif a.get("/Subtype") == "/Link" and a.get("/A") and a["/A"].get("/D") is not None:
                links.append((i, a["/A"]["/D"]))
    resolved = []
    for src, dest in links:
        if isinstance(dest, str) or hasattr(dest, "encode"):
            d = reader.named_destinations.get(str(dest))
            if d is not None:
                resolved.append((src, reader.get_destination_page_number(d), str(dest)))
        else:
            resolved.append((src, reader.get_page_number(dest[0].get_object()), ""))
    summary_page = next(i for i, p in enumerate(pages) if "Worst is F01" in p)
    assert any(s == summary_page and t == target_page for s, t, _ in resolved), (resolved, summary_page, target_page)


def test_html_report_mentions_open_the_finding_in_the_viewer():
    from utils.reports.html_report import HTMLReportGenerator
    sections, findings, ev = _mention_fixture()
    gen = HTMLReportGenerator(_eng(), sections, findings, [])
    import json
    blob = json.dumps(_payload(gen.generate()), ensure_ascii=False)
    assert 'class=\\"rw-xref\\" href=\\"#findings/F01\\">F01</a>' in blob
    assert "“Login page” (F01)" in blob and "[finding not in this report]" in blob
    assert "rw:finding" not in blob


def test_markdown_and_word_print_plain_references():
    from docx import Document
    from utils.reports.markdown_report import MarkdownReportGenerator
    from utils.reports.word.generator import DocxReportGenerator, starter_template_bytes
    sections, findings, _ = _mention_fixture()
    md = MarkdownReportGenerator(_eng(), sections, findings, []).generate()
    assert "Worst is F01, then F02" in md and "rw:" not in md and "finding not in this report" in md
    gen = DocxReportGenerator(_eng(), sections, findings, [], template_bytes=starter_template_bytes(),
                              storage=_Storage({"k1": _png()}))
    d = Document(io.BytesIO(gen.generate()))
    text = "\n".join(p.text for p in d.paragraphs)
    assert "Worst is F01, then F02" in text and "rw:" not in text and "See F01." in text


@pytest.mark.parametrize("md", [
    "[x](javascript:alert(1))",
    "[x](rw:finding/../../etc/passwd)",
    "[x](rw:finding/00000000-0000-0000-0000-000000000000/../x)",
    "[x](rw:finding/00000000-0000-0000-0000-000000000000?a=1)",
    "[x](rw:other/00000000-0000-0000-0000-000000000000)",
    "[x](rw:javascript:alert(1))",
    "[x](RW:finding/xyz)",
    "[x](#lightbox)",
    "[x](#F01)",
])
def test_rw_links_cannot_be_abused(md):
    from utils.reports import richtext, xrefs
    targets = xrefs.Targets({"00000000-0000-0000-0000-000000000000": "F01"}, {})
    for xref in (None, xrefs.html_xref(targets)):
        html = richtext.render(md, xref=xref)
        assert "href" not in html, html
        assert "rw-xref" not in html


def test_only_our_xref_links_keep_an_in_document_href():
    from utils.reports.html_sanitize import sanitise_html
    assert sanitise_html('<a class="rw-xref" href="#F03">F03</a>') == '<a class="rw-xref" href="#F03">F03</a>'
    for bad in ('<a class="rw-xref" href="javascript:alert(1)">x</a>', '<a class="rw-xref" href="#lightbox">x</a>',
                '<a class="rw-xref" href="#F03&quot; onclick=&quot;x">x</a>', '<a href="#F03">x</a>'):
        assert "href" not in sanitise_html(bad), bad


def test_nested_markdown_and_raw_html_in_a_mention_label():
    from utils.reports import richtext, xrefs
    fid = str(uuid.uuid4())
    targets = xrefs.Targets({fid: "F02"}, {})
    html = richtext.render(f"[**bold** <b>x</b>](rw:finding/{fid}) and <a class='rw-xref' href='#F02'>y</a>",
                           xref=xrefs.html_xref(targets))
    assert html.count('class="rw-xref"') == 1 and '<a class="rw-xref" href="#findings/F02">F02</a>' in html
    assert "&lt;a class=" in html                       # raw HTML stays text


def test_placeholder_characters_from_authors_are_dropped(tmp_path):
    from utils.reports.paged import PagedReportGenerator
    from utils.reports.paged.assets import check_images
    from utils.reports.paged.job import build_job
    from utils.reports.paged.worker import build_html
    gen = PagedReportGenerator(_eng(), [_blk("text", "T", "a\ue000b\ue001c")], [], [])
    job = build_job(gen, str(tmp_path))
    checked, dropped = check_images(job["assets"], str(tmp_path))
    html, _ = build_html(job, checked, dropped, str(tmp_path))
    assert "\ue000" not in html and "abc" in html


# ── API: pre-flight, library, mention targets, import ──────────────────────

async def _admin_eng(db, make_user, authenticate_as):
    from tests.factories import _make_engagement
    admin = await make_user(role="admin", username=f"m8_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    eng = await _make_engagement(db, created_by=admin.id)
    return admin, eng


async def _layout(client, eng_id, sections):
    r = await client.post(f"/engagements/{eng_id}/report-layouts",
                          json={"name": f"L {uuid.uuid4().hex[:4]}", "sections": sections})
    assert r.status_code == 201, r.text
    return r.json()


async def test_preflight_lists_unknown_variables_and_excluded_mentions(client, db_session, make_user,
                                                                      authenticate_as):
    from tests.factories import _make_finding
    admin, eng = await _admin_eng(db_session, make_user, authenticate_as)
    kept = await _make_finding(db_session, eng, title="Kept", severity="CRITICAL", status="OPEN")
    out = await _make_finding(db_session, eng, title="Out", severity="LOW", status="OPEN")
    layout = await _layout(client, eng.id, [
        {"block_type": "text", "title": "Intro",
         "content": f"{{{{ nope.var }}}} {{{{ engagement.start_date }}}} [F01](rw:finding/{kept.id}) "
                    f"[F02](rw:finding/{out.id}) [Figure 1](rw:figure/{uuid.uuid4()})"},
        {"block_type": "finding_details", "title": "F", "options": {"severities": ["CRITICAL"]}}])
    r = await client.post("/reports/preflight", json={"engagement_id": eng.id, "layout_id": layout["id"]})
    assert r.status_code == 200, r.text
    ws = r.json()["warnings"]
    sid = layout["sections"][0]["id"]
    var = [w for w in ws if w["kind"] == "unknown_variable"]
    assert len(var) == 1 and var[0]["section_id"] == sid
    assert "{{ nope.var }}" in var[0]["message"] and "{{ engagement.start_date }}" in var[0]["message"]
    exc = [w for w in ws if w["kind"] == "excluded_reference" and w["section_id"] == sid]
    assert len(exc) == 2 and any("“Out”" in w["message"] for w in exc) and any("figure" in w["message"] for w in exc)


async def test_mention_targets_numbers_findings_as_the_layout_does(client, db_session, make_user, authenticate_as):
    from models.evidence import Evidence
    from tests.factories import _assign, _make_engagement_role, _make_finding
    from models.permission import Permission
    admin, eng = await _admin_eng(db_session, make_user, authenticate_as)
    crit = await _make_finding(db_session, eng, title="Crit", severity="CRITICAL", status="OPEN", report_number=4)
    await _make_finding(db_session, eng, title="Low", severity="LOW", status="OPEN")
    db_session.add(Evidence(id=str(uuid.uuid4()), finding_id=crit.id, engagement_id=eng.id, filename="k",
                            original_filename="a.png", file_path="k", file_size=1, mime_type="image/png",
                            description="Shot", include_in_report=True))
    eng.last_report_number = 4
    await db_session.flush()
    layout = await _layout(client, eng.id, [
        {"block_type": "finding_details", "title": "F", "options": {"severities": ["CRITICAL"]}}])
    r = await client.get("/reports/mention-targets", params={"engagement_id": eng.id, "layout_id": layout["id"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(f["title"], f["ref"]) for f in body["findings"]] == [("Crit", "F04"), ("Low", None)]
    assert [(g["finding_ref"], g["caption"]) for g in body["figures"]] == [("F04", "Shot")]
    outsider = await make_user()
    await _assign(db_session, outsider, eng, await _make_engagement_role(db_session, [Permission.REPORT_VIEW.value]))
    authenticate_as(outsider)
    assert (await client.get("/reports/mention-targets", params={"engagement_id": eng.id})).status_code == 403


async def test_report_variables_catalogue(client, make_user, authenticate_as):
    assert (await client.get("/report-variables")).status_code == 401
    authenticate_as(await make_user())
    r = await client.get("/report-variables")
    assert r.status_code == 200
    names = [v["name"] for v in r.json()]
    assert "counts.testcases.total" in names and names[0] == "report.title"
    assert all(v["group"] and v["description"] and v["example"] for v in r.json())


async def test_library_crud_and_permissions(client, db_session, make_user, authenticate_as):
    from models.discussion import ActivityLog
    from models.permission import Permission
    from sqlalchemy import select
    from tests.factories import _grant
    reader = await make_user()
    authenticate_as(reader)
    assert (await client.get("/report-content")).status_code == 200
    assert (await client.post("/report-content", json={"name": "X"})).status_code == 403
    manager = await make_user()           # not an admin: the permission, not the role
    await _grant(db_session, manager, Permission.MANAGE_REPORT_LAYOUT_TEMPLATES.value)
    authenticate_as(manager)
    r = await client.post("/report-content", json={"name": "Scope note", "content": "In scope: {{ engagement.name }}",
                                                   "tags": ["scope", "scope"], "description": "d"})
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["tags"] == ["scope"] and item["is_system"] is False and item["used_in_layouts"] == 0
    r = await client.put(f"/report-content/{item['id']}", json={"content": "New text", "slug": "x",
                                                                  "is_system": True})
    assert r.status_code == 200 and r.json()["content"] == "New text" and r.json()["name"] == "Scope note"
    assert r.json()["slug"] is None and r.json()["is_system"] is False     # not writable
    found = (await client.get("/report-content", params={"q": "new tex"})).json()
    assert [x["id"] for x in found] == [item["id"]]
    assert (await client.post("/report-content", json={"name": "y" * 300})).status_code == 422
    assert (await client.post("/report-content", json={"name": "big", "content": "x" * 70000})).status_code == 422
    authenticate_as(reader)
    assert (await client.put(f"/report-content/{item['id']}", json={"content": "z"})).status_code == 403
    assert (await client.delete(f"/report-content/{item['id']}")).status_code == 403
    actions = (await db_session.execute(select(ActivityLog.action).where(ActivityLog.resource_id == item["id"])))
    assert {"created_report_content_item", "updated_report_content_item"} <= set(actions.scalars().all())


async def test_delete_copies_the_text_into_layout_and_template_blocks(client, db_session, make_user,
                                                                     authenticate_as):
    from models.report_layout import ReportSection
    from models.report_layout_template import ReportLayoutTemplateSection
    from sqlalchemy import select
    admin, eng = await _admin_eng(db_session, make_user, authenticate_as)
    item = (await client.post("/report-content", json={"name": "Legal", "content": "The legal paragraph."})).json()
    layout = await _layout(client, eng.id, [{"block_type": "text", "title": "Legal", "content": "",
                                             "content_ref_id": item["id"]}])
    r = await client.post("/report-layout-templates", json={
        "name": f"T {uuid.uuid4().hex[:4]}",
        "sections": [{"block_type": "text", "title": "Legal", "content": "", "content_ref_id": item["id"]}]})
    assert r.status_code == 201, r.text
    template_id = r.json()["id"]
    got = (await client.get(f"/report-content/{item['id']}")).json()
    assert (got["used_in_layouts"], got["used_in_templates"]) == (1, 1)
    r = await client.delete(f"/report-content/{item['id']}")
    assert r.status_code == 204 and not r.content
    sec = (await db_session.execute(select(ReportSection).where(ReportSection.id == layout["sections"][0]["id"])
                                    .execution_options(populate_existing=True))).scalar_one()
    assert (sec.content, sec.content_ref_id) == ("The legal paragraph.", None)
    tsec = (await db_session.execute(select(ReportLayoutTemplateSection)
                                     .where(ReportLayoutTemplateSection.template_id == template_id)
                                     .execution_options(populate_existing=True))).scalar_one()
    assert (tsec.content, tsec.content_ref_id) == ("The legal paragraph.", None)
    assert (await client.get(f"/report-content/{item['id']}")).status_code == 404


async def test_system_items_are_seeded_once_editable_and_not_deletable(client, db_session, make_user,
                                                                      authenticate_as):
    from seed_defaults import SYSTEM_CONTENT_ITEMS, add_report_content_items
    from models.report_content_item import ReportContentItem
    from sqlalchemy import select
    await add_report_content_items(db_session)
    rows = (await db_session.execute(select(ReportContentItem).where(ReportContentItem.is_system.is_(True))))\
        .scalars().all()
    assert {r.slug for r in rows} >= {s[0] for s in SYSTEM_CONTENT_ITEMS}
    sev = next(r for r in rows if r.slug == "severity-definitions")
    assert "| Critical | 9.0 – 10.0 |" in sev.content and "| Informational | 0.0 |" in sev.content
    sev.name = "Renamed by an admin"
    await db_session.flush()
    assert await add_report_content_items(db_session) == 0       # idempotent, even after a rename
    await _admin_eng(db_session, make_user, authenticate_as)
    r = await client.put(f"/report-content/{sev.id}", json={"content": "Our own wording"})
    assert r.status_code == 200 and r.json()["is_system"] and r.json()["slug"] == "severity-definitions"
    r = await client.delete(f"/report-content/{sev.id}")
    assert r.status_code == 409


async def test_engagement_import_points_mentions_at_the_new_ids(client, db_session, make_user, authenticate_as):
    from models.finding import Finding
    from models.report_layout import ReportLayout
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload
    from tests.factories import _make_finding
    from tests.transfer_factories import _export, _import
    admin, eng = await _admin_eng(db_session, make_user, authenticate_as)
    a = await _make_finding(db_session, eng, title="A", severity="HIGH", status="OPEN")
    await _make_finding(db_session, eng, title="B", severity="LOW", status="OPEN",
                        description=f"Builds on [F01](rw:finding/{a.id}).")
    other = str(uuid.uuid4())
    await _layout(client, eng.id, [{"block_type": "text", "title": "S",
                                    "content": f"[F01](rw:finding/{a.id}) [x](rw:finding/{other})"}])
    new_eng = await _import(client, await _export(client, eng.id))
    new_a = (await db_session.execute(select(Finding).where(Finding.engagement_id == new_eng, Finding.title == "A")))\
        .scalar_one()
    new_b = (await db_session.execute(select(Finding).where(Finding.engagement_id == new_eng, Finding.title == "B")))\
        .scalar_one()
    assert new_a.id != a.id and new_b.description == f"Builds on [F01](rw:finding/{new_a.id})."
    layout = (await db_session.execute(select(ReportLayout).where(ReportLayout.engagement_id == new_eng)
                                       .options(selectinload(ReportLayout.sections)))).scalar_one()
    text = next(s for s in layout.sections if s.title == "S").content
    assert f"rw:finding/{new_a.id}" in text and f"rw:finding/{other}" in text
