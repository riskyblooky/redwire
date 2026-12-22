"""Test case evidence in reports: screenshots and files attached to a test
case print with it (the test cases block's ``evidence`` option), as finding
evidence does: only evidence marked for reports, its own mark or the test
case's, numbered figures in the new PDF (inline or in an appendix), figure
mentions resolving to them, and the same items in the Classic PDF, Word,
HTML and Markdown.
"""

from __future__ import annotations

import io
import uuid
from types import SimpleNamespace

import pytest

from tests.report_factories import _engagement, _evidence, _profile, _tc, pdf_pages_text
from utils.reports.blocks import legacy
from utils.reports.content import build_report_document


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


def _png(w=240, h=160) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 90, 200)).save(buf, "PNG")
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


def _blk(kind, title="", options=None, content="", level=None):
    return SimpleNamespace(id=str(uuid.uuid4()), block_type=kind, section_type=legacy.section_type_for(kind),
                           title=title or kind, content=content, options=options, content_ref_id=None,
                           classification_level=level, classification_suffix=None, page_break_before=False)


def _world():
    shot = _evidence(mime_type="image/png", filename="k-shot", original_filename="vpn.png",
                     description="VPN portal after the spray")
    log = _evidence(description="Spray log", original_filename="spray.txt", mime_type="text/plain",
                    classification_level="S", classification_suffix="//LOG")
    hidden = _evidence(description="Not for the report", original_filename="x.png", mime_type="image/png",
                       filename="k-hidden", include_in_report=False)
    spray = _tc("Password spray", classification_level="C", evidence=[shot, log, hidden],
                description="Spray one password.")
    other = _tc("Quiet probe")
    return spray, other, (shot, log, hidden)


def _doc(sections, testcases, profile=None, extras=None):
    eng = _engagement(default="U") if profile else _engagement()
    eng.last_report_number = None
    return build_report_document(eng, sections, [], testcases, marking_profile=profile, extras=extras or {})


# ── content model ───────────────────────────────────────────────────────────

def test_only_evidence_marked_for_reports_with_its_own_mark_else_the_test_cases():
    spray, other, (shot, log, hidden) = _world()
    doc = _doc([_blk("test_cases", "Tests")], [spray, other], profile=_profile())
    t = doc.testcase(spray.id)
    assert [e.id for e in t.evidence] == [shot.id, log.id]
    assert t.evidence[0].mark.level == "C"            # inherits the test case
    assert t.evidence[1].mark.token == "(S//LOG)"     # its own
    assert doc.testcase(other.id).evidence == []
    # The banner covers the evidence's mark.
    assert doc.banner.level == "S"


def test_evidence_none_or_no_test_cases_block_carries_none():
    spray, other, _ = _world()
    doc = _doc([_blk("test_cases", "Tests", {"evidence": "none"})], [spray, other])
    assert all(t.evidence == [] for t in doc.testcases)
    # Detection results bring test cases in, not their evidence.
    doc = _doc([_blk("detection_results", "Detection")], [spray, other])
    assert doc.testcases and all(t.evidence == [] for t in doc.testcases)


def test_evidence_comes_from_block_inputs_when_the_route_did_not_load_it():
    spray, other, (shot, log, hidden) = _world()

    class _Raising(SimpleNamespace):
        @property
        def evidence(self):
            raise RuntimeError("lazy='raise'")
    bare = _Raising(**{k: v for k, v in vars(spray).items() if k != "evidence"})
    doc = _doc([_blk("test_cases", "Tests")], [bare])
    assert doc.testcases[0].evidence == []
    doc = _doc([_blk("test_cases", "Tests")], [bare], extras={"testcase_evidence": {spray.id: [shot, hidden]}})
    assert [e.id for e in doc.testcases[0].evidence] == [shot.id]


def test_figure_mentions_resolve_to_test_case_evidence():
    spray, other, (shot, log, hidden) = _world()
    text = f"See [old label](rw:figure/{shot.id}) and [gone](rw:figure/{hidden.id})."
    doc = _doc([_blk("text", "Intro", content=text), _blk("test_cases", "Tests")], [spray])
    body = doc.blocks[0].content
    assert "VPN portal after the spray" in body and f"rw:figure/{shot.id}" in body
    assert "figure not in this report" in body


# ── the new PDF ─────────────────────────────────────────────────────────────

def _paged(sections, testcases, **kw):
    from utils.reports.paged import PagedReportGenerator
    gen = PagedReportGenerator(_engagement(default=kw.pop("default", None)), sections, [], testcases, [],
                               storage=_Storage({"k-shot": _png(), "k-hidden": _png()}), **kw)
    return " ".join(" ".join(p.split()) for p in pdf_pages_text(gen.generate()))


def test_paged_prints_a_numbered_figure_and_the_attachment_under_the_test_case():
    spray, other, _ = _world()
    text = _paged([_blk("test_cases", "Tests")], [spray, other])
    assert "Figure 1. VPN portal after the spray" in text
    assert "Attachment: spray.txt (Spray log)" in text
    assert "Not for the report" not in text
    assert text.index("Password spray") < text.index("Figure 1.") < text.index("Quiet probe", text.index("Figure 1."))


def test_paged_appendix_mode_and_mentions_link_to_the_figure():
    spray, other, (shot, _l, _h) = _world()
    sections = [_blk("text", "Intro", content=f"As [x](rw:figure/{shot.id}) shows."),
                _blk("test_cases", "Tests", {"evidence": "appendix"})]
    text = _paged(sections, [spray, other])
    assert "As Figure 1 shows." in text
    assert "Test Case Evidence" in text
    assert text.index("Test Case Evidence") < text.index("Figure 1. VPN portal")


def test_paged_marks_test_case_evidence():
    spray, other, _ = _world()
    text = _paged([_blk("test_cases", "Tests")], [spray, other],
                  marking_profile=_profile(image_mark_anchors=["CAPTION"]), default="U")
    squashed = text.replace(" ", "")
    assert "(C)Figure1.VPNportal" in squashed           # caption anchor: inherited mark
    assert "(S//LOG)Attachment:spray.txt" in squashed   # attachment line: its own


# ── the other formats ───────────────────────────────────────────────────────

def test_classic_pdf_prints_test_case_evidence():
    from utils.reports import PDFReportGenerator
    spray, other, _ = _world()
    gen = PDFReportGenerator(_engagement(), [_blk("test_cases", "Tests")], [], [spray, other], [],
                             storage=_Storage({"k-shot": _png()}))
    out = gen.generate()
    text = " ".join(pdf_pages_text(out.getvalue() if hasattr(out, "getvalue") else out))
    assert "EVIDENCE & ATTACHMENTS" in text and "Spray log" in text and "Not for the report" not in text


def test_markdown_lists_test_case_evidence():
    from utils.reports.markdown_report import MarkdownReportGenerator
    spray, other, _ = _world()
    md = MarkdownReportGenerator(_engagement(), [_blk("test_cases", "Tests")], [], [spray, other]).generate()
    part = md[md.index("Password spray", md.index("| # |")):]
    assert "#### Evidence" in part and "- VPN portal after the spray [vpn.png]" in part
    assert "Not for the report" not in md


def test_word_context_carries_test_case_evidence_with_images():
    from utils.reports.word.generator import DocxReportGenerator
    spray, other, (shot, _l, _h) = _world()
    gen = DocxReportGenerator(_engagement(), [_blk("test_cases", "Tests")], [], [spray, other],
                              storage=_Storage({"k-shot": _png()}))
    ctx, images = gen.build_payload()
    ev = ctx["testcases"][0]["evidence"]
    assert [e["caption"] for e in ev] == ["VPN portal after the spray", "Spray log"]
    assert ev[0]["image"] and f"ev:{shot.id}" in images and ev[1]["image"] is None


def test_html_payload_carries_test_case_evidence():
    from utils.reports.html_report import HTMLReportGenerator
    spray, other, _ = _world()
    gen = HTMLReportGenerator(_engagement(), [_blk("test_cases", "Tests")], [], [spray, other],
                              storage=_Storage({"k-shot": _png()}))
    data = gen._build_report_data()
    ev = data["testcases"][0]["ev"]
    assert ev[0]["img"].startswith("data:image/") and ev[1]["file"] == "spray.txt"
    assert data["testcases"][1]["ev"] == []


def test_word_starter_prints_test_case_evidence():
    from docx import Document
    from utils.reports.word.generator import DocxReportGenerator
    spray, other, _ = _world()
    raw = DocxReportGenerator(_engagement(), [_blk("test_cases", "Tests")], [], [spray, other],
                              storage=_Storage({"k-shot": _png()})).generate()
    doc = Document(io.BytesIO(raw))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "Password spray: evidence" in text
    assert "VPN portal after the spray" in text and "(attached file spray.txt)" in text
    assert "Not for the report" not in text and "Quiet probe: evidence" not in text
    assert doc.inline_shapes                          # the screenshot
