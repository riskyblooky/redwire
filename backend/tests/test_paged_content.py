"""The paged PDF engine prints what the ReportLab engine prints (milestone
M2 of docs/report-engine-weasyprint.md): one test per parity item, read back
with pypdf text extraction (``report_factories.pdf_pages_text``) or, where
the item is about layout, from WeasyPrint's own page boxes.

Marking rows of the design's table 6.1 are asserted in depth by
``test_paged_marking.py``; the ones here are the places M2 added (figures,
stamps, detail entries, aggregates, per-row column, cover label)."""

from __future__ import annotations

import base64
import io
import re
import uuid
from types import SimpleNamespace

import pytest

from models.report_layout import SectionType
from tests.report_factories import (_engagement, _evidence, _finding, _profile, _section, _tc, golden_report,
                                    pdf_pages_text)


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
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
    bucket_name = "b"

    def __init__(self, files):
        store = self
        self.files = files

        class _S3:
            def download_fileobj(self, bucket, key, fh):
                if key not in store.files:
                    raise FileNotFoundError(key)
                fh.write(store.files[key])
        self.s3 = _S3()


def _gen(**kw):
    from utils.reports.paged import PagedReportGenerator
    kw.setdefault("engagement", _engagement())
    kw.setdefault("testcases", [])
    return PagedReportGenerator(**kw)


def _text(gen) -> list[str]:
    return pdf_pages_text(gen.generate())


def _body(gen) -> str:
    return " ".join(_text(gen))


def _html(gen, tmp_path) -> tuple[str, dict]:
    """The document HTML and view model, built as the render process
    builds them (without the isolated process)."""
    from utils.reports.paged.assets import check_images
    from utils.reports.paged.job import build_job
    from utils.reports.paged.worker import build_html
    tmp_path.mkdir(parents=True, exist_ok=True)
    job = build_job(gen, str(tmp_path))
    checked, dropped = check_images(job["assets"], str(tmp_path))
    html, view = build_html(job, checked, dropped, str(tmp_path))
    return html, view


def _layout(gen, tmp_path):
    """A laid-out WeasyPrint document for ``gen`` (in this process)."""
    from weasyprint import HTML
    from utils.reports.paged.assets import check_images
    from utils.reports.paged.fetcher import BASE_URL, JobFetcher
    from utils.reports.paged.job import build_job
    from utils.reports.paged.worker import build_html
    tmp_path.mkdir(parents=True, exist_ok=True)
    job = build_job(gen, str(tmp_path))
    checked, dropped = check_images(job["assets"], str(tmp_path))
    html, _view = build_html(job, checked, dropped, str(tmp_path))
    return HTML(string=html, base_url=BASE_URL, url_fetcher=JobFetcher(checked)).render()


FINDINGS = [_section(SectionType.FINDINGS, "Findings")]


def _golden(scheme, **profile):
    """The golden fixture with its marking profile copied and changed (the
    fixture's profile objects are shared between tests)."""
    kw = golden_report(scheme)
    if profile:
        kw["marking_profile"] = SimpleNamespace(**{**vars(kw["marking_profile"]), **profile})
    return kw


# ── the engine's test hook ──────────────────────────────────────────────────

def test_paged_generator_takes_the_reportlab_constructor():
    import inspect
    from utils.reports import PDFReportGenerator
    from utils.reports.paged import PagedReportGenerator
    old = inspect.signature(PDFReportGenerator.__init__).parameters
    new = inspect.signature(PagedReportGenerator.__init__).parameters
    assert list(old)[:len(old)] == [p for p in new if p in old]
    pdf = PagedReportGenerator(**golden_report("unmarked")).generate()
    assert isinstance(pdf, bytes) and pdf.startswith(b"%PDF")


# ── risk overview ───────────────────────────────────────────────────────────

def test_risk_overview_prints_rating_figures_donut_and_exposure():
    pages = _text(_gen(**golden_report("unmarked")))
    ov = next(p for p in pages if "Risk Overview" in p and "Overall risk posture" in p)
    assert "Critical" in ov and "CVSS 3.1 up to 9.8" in ov
    for label in ("FINDINGS", "ASSETS AFFECTED", "TEST CASES", "FIXED"):
        assert label in ov
    assert "5 findings" in ov                         # the donut's centre
    assert "EXPOSURE BY ASSET" in ov and "dc01" in ov and "portal.acme.test" in ov
    assert "Risk Overview" in pages[1]                 # listed in the contents


def test_risk_overview_follows_the_theme_switch_and_the_layout():
    off = SimpleNamespace(show_risk_overview=False)
    assert "Overall risk posture" not in _body(_gen(**{**golden_report("unmarked"), "theme": off}))
    text_only = _gen(sections=[_section(SectionType.TEXT, "Intro")], findings=[_finding("X", "HIGH")])
    body = _body(text_only)
    assert "Overall risk posture" not in body and "Attack Graph" not in body


# ── attack graph ────────────────────────────────────────────────────────────

def test_attack_graph_section_and_per_finding_path():
    pages = _text(_gen(**golden_report("unmarked")))
    graph = next(p for p in pages if "Attack Graph" in p and "Contents" not in p)
    assert graph
    f1 = next(p for p in pages if "F01 SQL injection in search CRITICALITY" in p)
    assert "ATTACK PATH" in f1 and "Attack succeeded" in f1      # T3 found it
    off = _body(_gen(**{**golden_report("unmarked"), "theme": SimpleNamespace(show_attack_graph=False)}))
    assert "ATTACK PATH" not in off and "Attack Graph" not in off


def test_attack_graph_too_tall_for_paper_is_left_out():
    """A column taller than twelve nodes is unreadable on a page: only the
    per-finding paths print (pdf/attack_graph.py's rule)."""
    host = SimpleNamespace(id="a1", name="host-1")
    findings = [_finding(f"Finding {i}", "LOW", assets=[host]) for i in range(14)]
    body = _body(_gen(sections=FINDINGS, findings=findings))
    assert "Attack Graph" not in body
    assert "ATTACK PATH" in body


def test_attack_graph_draws_chain_edges_and_vault_items():
    a, b = _finding("Initial access", "HIGH"), _finding("Domain admin", "CRITICAL")
    tc = _tc("Phish", findings=[a], is_executed=True, is_successful=True)
    chain = [{"source_type": "finding", "source_id": a.id, "target_type": "vault_item", "target_id": "v1"},
             {"source_type": "vault_item", "source_id": "v1", "target_type": "finding", "target_id": b.id}]
    gen = _gen(sections=FINDINGS + [_section(SectionType.TESTCASES, "Tests")], findings=[a, b], testcases=[tc],
               chain_edges=chain, chain_vault_items={"v1": {"name": "svc_backup hash", "item_type": "HASH"}})
    pages = _text(gen)
    path = next(p for p in pages if "Domain admin CRITICALITY" in p)
    assert "ATTACK PATH" in path and "svc_backup hash" in path


# ── test cases and cleanup: detail entries ──────────────────────────────────

def test_test_case_details_print_status_meta_and_markdown_fields():
    pages = _text(_gen(**golden_report("ic")))
    body = " ".join(pages)
    assert "3 test cases · 2 executed · 1 attack succeeded · 1 blocked" in body
    assert "Test Case Details" in body
    assert re.search(r"2\.1 \(U\) SQLi in search Attack succeeded CATEGORY Web DISCOVERED FINDINGS "
                     r"F01 SQL injection in search \(Critical\) STEPS Fuzz q", body), body
    assert re.search(r"1 \(C\) Kerberoasting Not executed CATEGORY AD DESCRIPTION Request TGS", body)


def test_cleanup_details_print_meta_and_markdown_fields():
    body = _body(_gen(**golden_report("ic")))
    assert re.search(r"1\. \(C\) Implant on dc01 TYPE File STATUS Pending LOCATION C:\\Windows\\Temp\\a\.exe "
                     r"ASSETS dc01 DESCRIPTION Beacon dropped during lateral movement\.", body), body


def test_detail_entries_are_marked_as_tables():
    """Row 19 / 20: a detail entry carries its mark in the title and in
    strips at the profile's table anchors."""
    body = _body(_gen(**_golden("ic", table_mark_anchors=["BOTTOM_LEFT"])))
    assert re.search(r"Created for the spray\. \(C\)", body), body          # cleanup 2's strip
    assert re.search(r"STEPS Fuzz q \(U\)", body), body                       # test case 2.1's strip


# ── evidence and figures ────────────────────────────────────────────────────

def _evidence_gen(profile, *, description="Intro", md=None, theme=None, level="S"):
    md_id = str(uuid.uuid4())
    if md is not None:
        description = f"{description}\n\n![{md}](/api/markdown-images/{md_id})"
    f = _finding("Stored XSS", "HIGH", classification_level=level, description=description,
                 evidence=[_evidence(mime_type="image/png", filename="k1", original_filename="one.png",
                                     description="First capture"),
                           _evidence(mime_type="text/plain", filename="k3", original_filename="log.txt",
                                     description="A log")])
    return _gen(engagement=_engagement(default="U"), sections=FINDINGS, findings=[f], theme=theme,
                storage=_Storage({"k1": _png(), "md": _png(color=(10, 90, 200))}),
                markdown_image_map={md_id: {"storage_key": "md", "content_type": "image/png"}},
                marking_profile=profile)


def test_evidence_caption_strips_and_attachment_line_carry_the_mark():
    gen = _evidence_gen(_profile(image_mark_anchors=["CAPTION", "TOP_RIGHT", "BOTTOM_LEFT"]))
    body = _body(gen)
    # TOP_RIGHT strip above the image, BOTTOM_LEFT below it, caption marked.
    assert re.search(r"EVIDENCE & ATTACHMENTS \(S\) \(S\) \(S\) Figure 1\. First capture \[one\.png\]", body), body
    assert "(S) Attachment: log.txt (A log)" in body


def test_stamped_evidence_is_burned_into_the_bitmap_and_overlaid_as_text():
    from PIL import Image
    from pypdf import PdfReader
    gen = _evidence_gen(_profile(image_mark_anchors=["BOTTOM_RIGHT"], stamp_images=True))
    pdf = gen.generate()
    assert gen.result["stamped"] == 1
    page = next(p for p in PdfReader(io.BytesIO(pdf)).pages if "First capture" in (p.extract_text() or ""))
    im = Image.open(io.BytesIO(page.images[0].data)).convert("RGB")
    w, h = im.size
    corner = im.crop((int(w * 0.8), int(h * 0.8), w, h))
    assert (255, 255, 255) in {c for _n, c in corner.getcolors(10000)}     # the burned pad
    assert im.getpixel((5, 5)) == (200, 30, 30)                          # the rest untouched
    text = page.extract_text()
    assert text.count("(S)") >= 3       # title, strip, the text over the stamp


def test_caption_only_profile_stamps_inline_images_top_left(tmp_path):
    gen = _evidence_gen(_profile(image_mark_anchors=["CAPTION"]), md="network diagram")
    html, view = _html(gen, tmp_path)
    fig = re.search(r'<span class="rw-mdfig" id="fig-1">.*?network diagram</span></span>', html, re.S).group(0)
    assert re.search(r'class="rw-stamp rw-mc-\d+ "[^>]*style="left:', fig)
    assert ">(S)</span>" in fig and "Figure 1." in fig and "network diagram" in fig
    assert "rw-pm" not in fig                       # the caption carries no second mark
    # Top left: the label starts near the image's left and top edges.
    left, top = (float(x) for x in re.search(r"left:([\d.]+)%;top:([\d.]+)%", fig).groups())
    assert left < 10 and top < 10
    pages = _text(_evidence_gen(_profile(image_mark_anchors=["CAPTION"]), md="network diagram"))
    page = next(p for p in pages if "Figure 1. network diagram" in p)
    # The inline image is marked once, on the picture (row 18); its caption
    # is not. Title, evidence caption, attachment line, the label.
    assert "Intro Figure 1. network diagram" in page and page.count("(S)") == 4, page


def test_figures_are_numbered_in_document_order():
    gen = _evidence_gen(None, md="before the evidence")
    body = _body(gen)
    assert body.index("Figure 1. before the evidence") < body.index("Figure 2. First capture")
    assert gen.result["figures"] == 2


def test_show_evidence_filenames_switch():
    on = _body(_evidence_gen(None))
    off = _body(_evidence_gen(None, theme=SimpleNamespace(show_evidence_filenames=False)))
    assert "Figure 1. First capture [one.png]" in on and "Attachment: log.txt (A log)" in on
    assert "[one.png]" not in off and "log.txt" not in off and "Attachment: A log" in off


# ── keep with next ──────────────────────────────────────────────────────────

def test_a_field_label_never_ends_a_page():
    """The label stays with the first lines of its field wherever the page
    breaks: descriptions of every length from 1 to 60 lines push the IMPACT
    label through the bottom of the first page."""
    findings = [_finding(f"Finding {n}", "LOW", description="\n\n".join(f"line {i} of finding {n}"
                                                                       for i in range(n)),
                         impact=f"zzimpactbody{n} follows its label")
                for n in range(1, 61)]
    pages = _text(_gen(sections=FINDINGS, findings=findings, theme=SimpleNamespace(show_risk_overview=False,
                                                                                    show_attack_graph=False)))
    for n in range(1, 61):
        page = next(p for p in pages if f"zzimpactbody{n} " in p)
        assert re.search(rf"IMPACT zzimpactbody{n} ", page), (n, page[-300:])


def test_a_chapter_heading_never_ends_a_page(tmp_path):
    from weasyprint.formatting_structure import boxes
    sections = [_section(SectionType.TEXT, f"Chapter {i}") for i in range(12)]
    for i, s in enumerate(sections):
        s.content = "\n\n".join(f"Paragraph {j} of chapter {i}." for j in range(3 + i * 4))
    doc = _layout(_gen(sections=sections, findings=[]), tmp_path)

    def last_block_class(box, found):
        for child in getattr(box, "children", []):
            if isinstance(child, (boxes.BlockBox, boxes.LineBox)) and not child.is_absolutely_positioned() \
                    and getattr(child, "style", None) is not None and child.style["position"] != "fixed":
                el = getattr(child, "element", None)
                if el is not None and el.get("class"):
                    found.append(el.get("class"))
                last_block_class(child, found)
        return found

    for page in doc.pages[1:]:
        classes = last_block_class(page._page_box, [])
        if classes:
            assert "rw-chapter" not in classes[-1], classes[-5:]


# ── author markdown ─────────────────────────────────────────────────────────

def _text_section(md: str, title: str = "Notes", page_break: bool = False):
    return SimpleNamespace(section_type=SectionType.TEXT, title=title, content=md, page_break_before=page_break,
                           classification_level=None, classification_suffix=None)


def _md_body(md: str) -> str:
    return _body(_gen(sections=[_text_section(md)], findings=[]))


def test_ordered_and_nested_lists_as_the_editor_writes_them():
    body = _md_body("Steps:\n1. First\n   1. Inner one\n   2. Inner two\n2. Second\n\n- a\n  - b\n    - c")
    # Markers are drawn after the item text, so they extract after it.
    assert "Steps: First Inner one Inner two Second a b c" in body, body
    assert "1. a. b. 2. • ◦ ▪" in body, body


def test_code_blocks_keep_their_whitespace():
    from pypdf import PdfReader
    gen = _gen(sections=[_text_section("```\nfor h in $(cat hosts); do\n    nxc smb \"$h\"\ndone\n```", "Code")],
               findings=[])
    raw = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(gen.generate())).pages)
    lines = [ln.rstrip() for ln in raw.splitlines()]
    i = lines.index("for h in $(cat hosts); do")
    assert lines[i + 1].startswith("    nxc smb") or lines[i + 1].startswith("nxc smb")
    assert lines[i + 2] == "done"


def test_tables_strikethrough_and_task_lists(tmp_path):
    md = "| Tool | Version |\n|---|---|\n| nmap | 7.94 |\n\n~~retired~~ kept\n\n- [x] done item\n- [ ] open item"
    gen = _gen(sections=[_text_section(md)], findings=[])
    body = _body(gen)
    assert "Tool Version nmap 7.94" in body
    assert "retired kept" in body and "☑ done item" in body and "☐ open item" in body
    html, _ = _html(gen, tmp_path)
    assert "<del>retired</del>" in html


def test_long_unbroken_strings_wrap_inside_the_page(tmp_path):
    token = "A" * 30 + "".join(f"{i:04d}" for i in range(300))
    gen = _gen(sections=FINDINGS, findings=[_finding("Long", "LOW", description=f"Token: {token}",
                                                     references=f"https://x.example/{token}")])
    doc = _layout(gen, tmp_path)
    from weasyprint.formatting_structure import boxes

    def widest(box, out):
        for child in getattr(box, "children", []):
            if isinstance(child, boxes.TextBox):
                out.append(child.position_x + child.width)
            widest(child, out)
        return out

    for page in doc.pages:
        right = max(widest(page._page_box, []), default=0)
        assert right <= page.width + 0.5, right
    body = _body(_gen(sections=FINDINGS, findings=[_finding("Long", "LOW", description=f"Token: {token}")]))
    assert token in body.replace(" ", "")


def test_cjk_text_prints_with_the_bundled_face():
    from pypdf import PdfReader
    title = "管理者パスワードが平文で保存されている"
    gen = _gen(sections=FINDINGS, findings=[_finding(title, "HIGH", description="서버 설정 파일에서 발견됨")])
    pdf = gen.generate()
    body = " ".join(pdf_pages_text(pdf))
    assert title in body.replace(" ", "") and "서버" in body
    fonts = set()
    for page in PdfReader(io.BytesIO(pdf)).pages:
        for f in (page["/Resources"].get("/Font") or {}).values():
            fonts.add(str(f.get_object().get("/BaseFont")))
    assert any("CJK" in f for f in fonts), fonts


# ── marking places M2 added ─────────────────────────────────────────────────

def test_per_row_mark_column_in_every_table():
    body = _body(_gen(**_golden("ic", table_per_row_marks=True)))
    assert re.search(r"MARK REF TITLE SEVERITY SCORE STATUS PAGE \(S\) F01 SQL injection in search", body), body
    assert re.search(r"MARK # TEST CASE CATEGORY RESULT FINDINGS \(C\) 1 Kerberoasting", body), body
    assert re.search(r"MARK ARTIFACT TYPE STATUS LOCATION ASSETS \(C\) Implant on dc01", body), body


def test_aggregates_carry_the_engagement_default_mark():
    """Row 13: the severity chart and the risk overview are marked with the
    engagement's default mark (C in the golden IC fixture), not with the
    highest finding's."""
    body = _body(_gen(**_golden("ic", table_mark_anchors=["TOP_RIGHT"])))
    assert re.search(r"Severity Distribution \(C\) 1 Critical", body), body
    assert re.search(r"Risk Overview \(C\) Critical", body), body
    # The summary table carries its highest row's mark.
    assert re.search(r"Findings Summary \(S\) REF", body), body


def test_cover_label_is_left_out_when_the_report_is_marked():
    theme = SimpleNamespace(footer_text="PROPRIETARY")
    unmarked = _text(_gen(**{**golden_report("unmarked"), "theme": theme}))
    marked = _text(_gen(**{**golden_report("tlp"), "theme": theme}))
    assert "PROPRIETARY" in unmarked[0]
    assert "PROPRIETARY" not in marked[0] and "TLP:AMBER" in marked[0]


def test_tlp_banner_is_a_chip(tmp_path):
    html, _ = _html(_gen(**golden_report("tlp")), tmp_path)
    assert html.count('class="rw-banner rw-banner-top rw-banner-chip"') == 1
    html, _ = _html(_gen(**golden_report("ic")), tmp_path / "ic")
    assert "rw-banner-chip" not in html.split("<body", 1)[1]


# ── document features and theme switches ────────────────────────────────────

def test_metadata_subject_creator_keywords_with_reference_and_version():
    from pypdf import PdfReader
    theme = SimpleNamespace(report_reference="RT-2026-014", report_version="1.2")
    gen = _gen(**{**golden_report("ic"), "theme": theme})
    gen.author = "Jane Operator"
    md = PdfReader(io.BytesIO(gen.generate())).metadata
    assert md.title == "SECRET — Op Nightfall — Red Team Assessment Report"
    assert md.subject == "Red Team Assessment Report for ACME <Corp>"
    assert md.author == "Jane Operator"
    assert re.fullmatch(r"RedWire \d+\.\d+\.\d+.*", md.creator)
    assert md["/Keywords"] == "RT-2026-014, Version 1.2"


def test_section_page_break_before():
    a = _text_section("short", "Alpha")
    b = _text_section("also short", "Bravo", page_break=True)
    c = _text_section("same page", "Charlie")
    pages = _text(_gen(sections=[a, b, c], findings=[]))
    alpha = next(i for i, p in enumerate(pages) if "Alpha short" in p)
    bravo = next(i for i, p in enumerate(pages) if "Bravo also short" in p)
    charlie = next(i for i, p in enumerate(pages) if "Charlie same page" in p)
    assert bravo == alpha + 1 and charlie == bravo
    assert pages[bravo].lstrip().startswith("Op Bravo") or pages[bravo].index("Bravo") < 20


def test_layout_without_test_cases_prints_no_test_case_content():
    kw = golden_report("unmarked")
    kw["sections"] = [s for s in kw["sections"] if s.section_type != SectionType.TESTCASES]
    body = _body(_gen(**kw))
    assert "Kerberoasting" not in body and "Test Case Details" not in body
    assert "SQLi in search" not in body          # not even in an attack path


def test_severity_bar_and_table_colours_follow_the_theme(tmp_path):
    html, _ = _html(_gen(**golden_report("unmarked")), tmp_path)
    assert 'class="rw-finding-head rw-sevbar rw-sevbar-critical"' in html
    theme = SimpleNamespace(show_finding_severity_bar=False, table_header_bg="#123456",
                            table_header_text="#FEDCBA", table_alt_row_bg="#ABCDEF")
    html, _ = _html(_gen(**{**golden_report("unmarked"), "theme": theme}), tmp_path / "b")
    assert "rw-sevbar" not in html.split("<body", 1)[1]
    root = re.search(r":root\{[^}]*\}", html).group(0).lower()
    assert "--rw-table-head-bg:#123456" in root and "--rw-table-head-fg:#fedcba" in root
    assert "--rw-zebra:#abcdef" in root
    off = SimpleNamespace(table_zebra_enabled=False)
    html, _ = _html(_gen(**{**golden_report("unmarked"), "theme": off}), tmp_path / "c")
    assert "--rw-zebra:transparent" in re.search(r":root\{[^}]*\}", html).group(0).lower()


def test_page_numbers_cover_and_page_size_switches():
    from pypdf import PdfReader
    theme = SimpleNamespace(show_page_numbers=False, show_cover_page=False, page_size="a4")
    pdf = _gen(**{**golden_report("unmarked"), "theme": theme}).generate()
    pages = pdf_pages_text(pdf)
    assert not any(re.search(r"\bPage \d", p) for p in pages)
    assert pages[0].lstrip().startswith("Contents") or "Contents" in pages[0][:40]
    box = PdfReader(io.BytesIO(pdf)).pages[0].mediabox
    assert (round(float(box.width)), round(float(box.height))) == (595, 842)
    letter = PdfReader(io.BytesIO(_gen(**golden_report("unmarked")).generate())).pages[0].mediabox
    assert (round(float(letter.width)), round(float(letter.height))) == (612, 792)


def test_logo_prints_on_the_cover_and_in_the_running_header():
    from pypdf import PdfReader
    logo = "data:image/png;base64," + base64.b64encode(_png(120, 40, (20, 120, 60))).decode()
    theme = SimpleNamespace(logo_base64=logo, header_left="Acme Security")
    reader = PdfReader(io.BytesIO(_gen(**{**golden_report("unmarked"), "theme": theme}).generate()))
    assert len(reader.pages[0].images) == 1                   # cover
    for page in reader.pages[1:]:
        assert len(page.images) >= 1, "header logo missing"
        assert "Acme Security" in page.extract_text()
