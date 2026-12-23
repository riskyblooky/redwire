"""Draft and final issued report versions, and report review
(utils/report_review.py): the admin setting, the gate on issuing a final,
the two-person rule, who can review, notifications, the export / import
round trip, the migration's backfill, and what the document prints
(document control in PDF, Word and HTML, the cover, ``report.status``)."""

from __future__ import annotations

import importlib.util
import io
import json
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from models.engagement_report import EngagementReport
from models.finding import Severity
from models.notification import Notification
from models.permission import Permission
from models.report_review import ReportReview
from tests.factories import _assign, _make_engagement, _make_engagement_role
from tests.factories import _make_finding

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


async def _layout(db, eng):
    from models.report_layout import ReportLayout, ReportSection, SectionType
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Main")
    db.add(layout)
    await db.flush()
    db.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.FINDINGS,
                         title="Findings", sort_order=0))
    await db.flush()
    return layout


async def _finding(db, eng, title, severity, minutes):
    from datetime import timedelta
    return await _make_finding(db, eng, title=title, severity=severity, status="OPEN",
                               created_at=datetime(2026, 1, 1) + timedelta(minutes=minutes))


async def _issue(client, eng_id, report_id, **body):
    return await client.post(f"/engagements/{eng_id}/reports/{report_id}/issue", json=body)


@pytest.fixture(autouse=True)
def _own_render_slot(monkeypatch):
    from utils.reports import render_slot as rs
    key = f"test:render:slot:{uuid.uuid4().hex}"
    monkeypatch.setattr(rs, "SLOT_KEY", key)
    monkeypatch.setattr(rs, "STARTED_KEY", key + ":started")


async def _save(client, eng_id, layout_id, draft: bool, version=None):
    settings = {"layout_id": layout_id, "report_format": "pdf", "draft": draft}
    if version:
        settings["version"] = version
    r = await client.post("/reports/save-to-engagement",
                          data={"engagement_id": eng_id, "filename": "Report.pdf", "settings": json.dumps(settings)},
                          files={"file": ("Report.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()["report_id"]


async def _policy(client, required: bool, min_approvals: int = 1):
    r = await client.put("/admin/settings/report-review", json={"required": required, "min_approvals": min_approvals})
    assert r.status_code == 200, r.text


async def _review(client, eng_id, rid, verdict):
    return await client.post(f"/engagements/{eng_id}/reports/{rid}/reviews", json={"status": verdict})


async def _state(client, eng_id):
    r = await client.get(f"/engagements/{eng_id}/reports/review-state")
    assert r.status_code == 200, r.text
    return r.json()


async def _world(db, make_user):
    """An engagement with a layout and a finding; an admin (who generates
    and issues), two reviewers with report_generate, a member who can only
    see evidence, and an outsider with report_generate elsewhere."""
    admin = await make_user(role="admin")
    eng = await _make_engagement(db)
    other = await _make_engagement(db)
    layout = await _layout(db, eng)
    await _finding(db, eng, "One", Severity.HIGH, 1)
    writer = await _make_engagement_role(db, [Permission.REPORT_GENERATE.value, Permission.EVIDENCE_VIEW.value])
    viewer = await _make_engagement_role(db, [Permission.EVIDENCE_VIEW.value])
    blind = await _make_engagement_role(db, [Permission.REPORT_GENERATE.value])
    ann, bob, vic, out, gen = [await make_user(role="operator") for _ in range(5)]
    await _assign(db, ann, eng, writer)
    await _assign(db, bob, eng, writer)
    await _assign(db, vic, eng, viewer)
    await _assign(db, out, other, writer)
    await _assign(db, gen, eng, blind)
    return SimpleNamespace(admin=admin, eng=eng.id, layout=layout.id, ann=ann, bob=bob, vic=vic, out=out, gen=gen)


async def _report(db, rid) -> EngagementReport:
    return (await db.execute(select(EngagementReport).where(EngagementReport.id == rid)
                             .execution_options(populate_existing=True))).scalar_one()


# ── policy off ───────────────────────────────────────────────────────────────

async def test_without_review_a_final_issues_freely_and_follows_the_draft(client, db_session, make_user,
                                                                          authenticate_as, mem_storage):
    w = await _world(db_session, make_user)
    authenticate_as(w.admin)
    assert (await client.get("/admin/settings/report-review")).json() == {"required": False, "min_approvals": 1}
    # A final straight away.
    first = await _save(client, w.eng, w.layout, draft=False)
    r = await _issue(client, w.eng, first)
    assert r.status_code == 200, r.text
    assert r.json()["report"]["issue_status"] == "FINAL" and r.json()["report"]["approved_from_id"] is None
    # A draft (status unset: the watermarked file says draft), reviewed optionally.
    draft = await _save(client, w.eng, w.layout, draft=True, version="1.1")
    body = (await _issue(client, w.eng, draft)).json()["report"]
    assert body["issue_status"] == "DRAFT" and body["review_open"] is True
    authenticate_as(w.ann)
    assert (await _review(client, w.eng, draft, "APPROVED")).status_code == 200
    # No notification to reviewers when review isn't required; the issuer hears about the verdict.
    notes = (await db_session.execute(select(Notification.user_id, Notification.event_type))).all()
    assert (w.bob.id, "report_review_requested") not in notes
    assert (w.admin.id, "report_reviewed") in notes
    authenticate_as(w.admin)
    final = await _save(client, w.eng, w.layout, draft=False)
    body = (await _issue(client, w.eng, final, status="FINAL")).json()["report"]
    assert body["approved_from_id"] == draft
    assert [a["name"] for a in body["approvals"]] == [w.ann.full_name or w.ann.username]
    # The draft's reviews are closed now.
    authenticate_as(w.bob)
    r = await _review(client, w.eng, draft, "APPROVED")
    assert r.status_code == 409 and "newer version" in r.json()["detail"]


async def test_the_file_says_what_it_is(client, db_session, make_user, authenticate_as, mem_storage):
    w = await _world(db_session, make_user)
    authenticate_as(w.admin)
    draft = await _save(client, w.eng, w.layout, draft=True)
    r = await _issue(client, w.eng, draft, status="FINAL")
    assert r.status_code == 409 and "watermarked" in r.json()["detail"]
    final = await _save(client, w.eng, w.layout, draft=False)
    r = await _issue(client, w.eng, final, status="DRAFT")
    assert r.status_code == 409 and "final copy" in r.json()["detail"]
    # The old flag still issues a watermarked file: as a draft.
    assert (await _issue(client, w.eng, draft, issue_draft=True)).json()["report"]["issue_status"] == "DRAFT"
    # An uploaded file can go out as either.
    up = await client.post(f"/engagements/{w.eng}/reports/upload", files={"file": ("Theirs.pdf", PDF, "application/pdf")})
    assert (await _issue(client, w.eng, up.json()["id"], status="DRAFT")).json()["report"]["issue_status"] == "DRAFT"


# ── policy on ────────────────────────────────────────────────────────────────

async def test_required_review_gates_the_final(client, db_session, make_user, authenticate_as, mem_storage):
    w = await _world(db_session, make_user)
    authenticate_as(w.admin)
    await _policy(client, True, 2)

    # Nothing issued yet: a final needs a reviewed draft first.
    final = await _save(client, w.eng, w.layout, draft=False)
    st = await _state(client, w.eng)
    assert st["required"] and not st["final_allowed"] and "draft first" in st["final_blocked_reason"]
    r = await _issue(client, w.eng, final, status="FINAL")
    assert r.status_code == 409 and "draft first" in r.json()["detail"]

    # Issue a draft: the members who can review it are told, not the
    # evidence-only member, not one who can't open the file, not the
    # outsider, not the issuer.
    draft = await _save(client, w.eng, w.layout, draft=True, version="0.9")
    assert (await _issue(client, w.eng, draft)).status_code == 200
    asked = set((await db_session.execute(select(Notification.user_id).where(
        Notification.event_type == "report_review_requested"))).scalars())
    assert asked == {w.ann.id, w.bob.id}

    # The two-person rule: whoever issued it can't review it.
    r = await _review(client, w.eng, draft, "APPROVED")
    assert r.status_code == 409 and "can't review it" in r.json()["detail"]

    # Who may review: report_generate on this engagement, and evidence_view
    # to open the file (a member who can't open it can't approve it either).
    authenticate_as(w.vic)
    assert (await _review(client, w.eng, draft, "APPROVED")).status_code == 403
    authenticate_as(w.gen)
    assert (await _review(client, w.eng, draft, "APPROVED")).status_code == 403
    assert (await client.get(f"/engagements/{w.eng}/reports/review-state")).status_code == 403
    authenticate_as(w.out)
    assert (await _review(client, w.eng, draft, "APPROVED")).status_code == 403

    # One approval of two, and one reviewer asking for changes.
    authenticate_as(w.ann)
    assert (await _review(client, w.eng, draft, "APPROVED")).status_code == 200
    authenticate_as(w.bob)
    assert (await _review(client, w.eng, draft, "CHANGES_REQUESTED")).status_code == 200
    authenticate_as(w.admin)
    st = await _state(client, w.eng)
    assert (st["approvals"], st["changes_requested"], st["draft_id"]) == (1, 1, draft)
    assert not st["final_allowed"] and "asked for changes on draft v0.9" in st["final_blocked_reason"]
    assert (await _issue(client, w.eng, final, status="FINAL")).status_code == 409

    # Bob changes his mind: two approvals, none asking for changes.
    authenticate_as(w.bob)
    assert (await _review(client, w.eng, draft, "APPROVED")).status_code == 200
    authenticate_as(w.admin)
    assert (await _state(client, w.eng))["final_allowed"] is True
    reports = (await client.get(f"/engagements/{w.eng}/reports")).json()["items"]
    d = next(x for x in reports if x["id"] == draft)
    assert sorted(x["status"] for x in d["reviews"]) == ["APPROVED", "APPROVED"]
    assert {x["reviewer_username"] for x in d["reviews"]} == {w.ann.username, w.bob.username}

    r = await _issue(client, w.eng, final, status="FINAL")
    assert r.status_code == 200, r.text
    rep = await _report(db_session, final)
    assert rep.issue_status == "FINAL" and rep.approved_from_id == draft
    assert sorted(a["reviewer_id"] for a in rep.approvals) == sorted([w.ann.id, w.bob.id])

    # The final is the latest: the next final needs a new draft again.
    again = await _save(client, w.eng, w.layout, draft=False)
    r = await _issue(client, w.eng, again, status="FINAL")
    assert r.status_code == 409 and "already final" in r.json()["detail"]


async def test_min_approvals_and_withdrawing(client, db_session, make_user, authenticate_as, mem_storage):
    w = await _world(db_session, make_user)
    authenticate_as(w.admin)
    await _policy(client, True, 1)
    draft = await _save(client, w.eng, w.layout, draft=True)
    await _issue(client, w.eng, draft)
    authenticate_as(w.ann)
    await _review(client, w.eng, draft, "APPROVED")
    authenticate_as(w.admin)
    assert (await _state(client, w.eng))["final_allowed"] is True
    authenticate_as(w.ann)
    assert (await client.delete(f"/engagements/{w.eng}/reports/{draft}/reviews/mine")).status_code == 204
    authenticate_as(w.admin)
    st = await _state(client, w.eng)
    assert not st["final_allowed"] and "0 of 1 required approval." in st["final_blocked_reason"]


async def test_only_an_issued_draft_can_be_reviewed(client, db_session, make_user, authenticate_as, mem_storage):
    w = await _world(db_session, make_user)
    authenticate_as(w.admin)
    saved = await _save(client, w.eng, w.layout, draft=True)
    authenticate_as(w.ann)
    r = await _review(client, w.eng, saved, "APPROVED")
    assert r.status_code == 409 and "issued draft" in r.json()["detail"]
    assert (await _review(client, w.eng, saved, "MAYBE")).status_code == 422


async def test_preflight_says_a_final_is_blocked(client, db_session, make_user, authenticate_as, mem_storage):
    w = await _world(db_session, make_user)
    authenticate_as(w.admin)

    async def blocked(draft):
        r = await client.post("/reports/preflight", json={"engagement_id": w.eng, "layout_id": w.layout,
                                                          "report_format": "pdf", "draft": draft})
        assert r.status_code == 200, r.text
        return [x["message"] for x in r.json()["warnings"] if x["kind"] == "final_blocked"]
    assert await blocked(False) == []
    await _policy(client, True)
    [msg] = await blocked(False)
    assert "can't be issued yet" in msg and "draft first" in msg
    assert await blocked(True) == []


async def test_review_config_is_site_settings(client, make_user, authenticate_as):
    op = await make_user(role="operator")
    authenticate_as(op)
    assert (await client.get("/admin/settings/report-review")).status_code == 403
    assert (await client.put("/admin/settings/report-review", json={"required": True})).status_code == 403
    authenticate_as(await make_user(role="admin"))
    assert (await client.put("/admin/settings/report-review",
                             json={"required": True, "min_approvals": 0})).status_code == 422
    await _policy(client, True, 3)
    assert (await client.get("/admin/settings/report-review")).json() == {"required": True, "min_approvals": 3}


# ── export / import ──────────────────────────────────────────────────────────

async def test_export_import_keeps_status_reviews_and_approvals(client, db_session, make_user, authenticate_as,
                                                                mem_storage):
    from tests.transfer_factories import _export, _import
    w = await _world(db_session, make_user)
    authenticate_as(w.admin)
    draft = await _save(client, w.eng, w.layout, draft=True)
    await _issue(client, w.eng, draft)
    authenticate_as(w.ann)
    await _review(client, w.eng, draft, "APPROVED")
    authenticate_as(w.bob)
    await _review(client, w.eng, draft, "CHANGES_REQUESTED")
    authenticate_as(w.admin)
    await _review(client, w.eng, draft, "CHANGES_REQUESTED")  # 409, the issuer: not recorded
    await client.delete(f"/engagements/{w.eng}/reports/{draft}/reviews/mine")
    authenticate_as(w.bob)
    await _review(client, w.eng, draft, "APPROVED")
    authenticate_as(w.admin)
    final = await _save(client, w.eng, w.layout, draft=False)
    assert (await _issue(client, w.eng, final, status="FINAL")).status_code == 200
    blob = await _export(client, w.eng)
    db_session.expunge_all()

    # Reviewers mapped to local users come along; the importer becomes the issuer.
    new_eng = await _import(client, blob, {w.ann.id: w.ann.id, w.bob.id: w.bob.id, w.admin.id: w.admin.id})
    reps = {r.issue_status: r for r in (await db_session.execute(select(EngagementReport).where(
        EngagementReport.engagement_id == new_eng))).scalars()}
    assert set(reps) == {"DRAFT", "FINAL"}
    assert reps["FINAL"].approved_from_id == reps["DRAFT"].id
    assert sorted(a["reviewer_id"] for a in reps["FINAL"].approvals) == sorted([w.ann.id, w.bob.id])
    revs = (await db_session.execute(select(ReportReview.reviewer_id, ReportReview.status)
                                     .where(ReportReview.report_id == reps["DRAFT"].id))).all()
    assert sorted(revs) == sorted([(w.ann.id, "APPROVED"), (w.bob.id, "APPROVED")])

    # Unmapped reviewers are dropped, never re-attributed to the importer.
    other = await _import(client, blob)
    d = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.engagement_id == other, EngagementReport.issue_status == "DRAFT"))).scalar_one()
    assert (await db_session.execute(select(ReportReview).where(ReportReview.report_id == d.id))).all() == []
    f = (await db_session.execute(select(EngagementReport).where(
        EngagementReport.engagement_id == other, EngagementReport.issue_status == "FINAL"))).scalar_one()
    assert [a["reviewer_id"] for a in f.approvals] == [None, None] and all(a["name"] for a in f.approvals)


# ── the migration ────────────────────────────────────────────────────────────

async def test_migration_backfill_makes_issued_reports_final_unless_watermarked(db_session):
    from models.engagement_report import ReportSource
    from models.evidence import Evidence
    path = next(Path(__file__).resolve().parents[1].glob("alembic/versions/*_7bf60d6c18b7_*.py"))
    spec = importlib.util.spec_from_file_location("_mig_7bf60d6c18b7", path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)
    eng = await _make_engagement(db_session)

    async def rep(issued, settings, fmt="pdf"):
        ev = Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, filename=f"k/{uuid.uuid4().hex}",
                      original_filename="r", file_path="k", file_size=1, mime_type="application/pdf")
        db_session.add(ev)
        await db_session.flush()
        r = EngagementReport(id=str(uuid.uuid4()), engagement_id=eng.id, evidence_id=ev.id,
                             source=ReportSource.GENERATED, format=fmt, settings=settings,
                             issued_at=datetime(2026, 1, 1) if issued else None)
        db_session.add(r)
        await db_session.flush()
        return r.id
    ids = {"final": await rep(True, {"draft": False}), "old": await rep(True, None),
           "draft": await rep(True, {"draft": True}), "md": await rep(True, {"draft": True}, "markdown"),
           "unissued": await rep(False, {"draft": True})}
    await db_session.execute(mig.BACKFILL)
    db_session.expire_all()
    got = dict((await db_session.execute(select(EngagementReport.id, EngagementReport.issue_status).where(
        EngagementReport.id.in_(list(ids.values()))))).all())
    assert {k: got[v] for k, v in ids.items()} == {"final": "FINAL", "old": "FINAL", "draft": "DRAFT",
                                                   "md": "FINAL", "unissued": None}


# ── what the document prints ─────────────────────────────────────────────────

ISSUED = [
    {"version": "0.9", "reference": "RT-1", "date": "December 1, 2026", "label": "For review", "issuer": "Ada Lead",
     "sha256": "", "status": "Draft",
     "reviews": [{"name": "Rex Reviewer", "verdict": "Changes requested", "date": "December 2, 2026"},
                 {"name": "Quinn Checker", "verdict": "Approved", "date": "December 3, 2026"}]},
    {"version": "1.0", "reference": "RT-1", "date": "December 5, 2026", "label": "Final", "issuer": "Ada Lead",
     "sha256": "", "status": "Final",
     "reviews": [{"name": "Quinn Checker", "verdict": "Approved", "date": "December 3, 2026"}]},
]
APPROVALS = [{"name": "Pat Approver", "verdict": "Approved", "date": "December 9, 2026"}]


def _layout_dc(options=None):
    from tests import ua_fixtures as U
    return [U.blk("document_control", "Document control", options)] if options else [
        U.blk("document_control", "Document control")]


def _kw(layout, draft):
    from tests import ua_fixtures as U
    findings, testcases, cleanup, chain, extras, storage, md_map = U._world()
    extras = {**extras, "reports": ISSUED, "draft_approvals": APPROVALS}
    return dict(engagement=U._eng(None), sections=layout, findings=findings, testcases=testcases,
                cleanup_artifacts=cleanup, theme=U.theme(), storage=storage, markdown_image_map=md_map,
                chain_edges=chain, block_inputs={"extras": extras}), draft


def _gen(cls, layout, draft):
    kw, draft = _kw(layout, draft)
    g = cls(**kw)
    g.draft = draft
    g.doc.use_report_identity(None, None, draft=draft)
    return g


def _pdf(layout, draft) -> str:
    from tests.report_factories import pdf_pages_text
    from utils.reports.paged import PagedReportGenerator
    return " ".join(" ".join(pdf_pages_text(_gen(PagedReportGenerator, layout, draft).generate())).split())


def _html(layout, draft) -> str:
    import re
    from utils.reports import HTMLReportGenerator
    html = _gen(HTMLReportGenerator, layout, draft).generate()
    return re.search(r"window\.__REPORT__ = (\{.*?\});\n", html).group(1)


def _word(layout, draft) -> str:
    from docx import Document
    from utils.reports.word.generator import DocxReportGenerator
    d = Document(io.BytesIO(_gen(DocxReportGenerator, layout, draft).generate()))
    return "\n".join("".join(t.text or "" for t in el.iter() if t.tag.endswith("}t"))
                     for el in d.element.body.iter() if el.tag.endswith("}p"))


@pytest.mark.parametrize("render", [_pdf, _html, _word], ids=["pdf", "html", "docx"])
def test_document_control_prints_status_and_reviews(render):
    final = render(_layout_dc(), False)
    for needle in ("Final", "Pat Approver", "Rex Reviewer", "Changes requested", "Quinn Checker", "Reviews"):
        assert needle in final, needle
    draft = render(_layout_dc(), True)
    assert "Draft" in draft and "Pat Approver" not in draft     # a draft hasn't been approved yet
    hidden = render(_layout_dc({"show_reviews": False, "show_status": False}), False)
    for needle in ("Pat Approver", "Rex Reviewer", "Changes requested"):
        assert needle not in hidden, needle


def test_document_control_view_model():
    from tests import ua_fixtures as U
    from utils.reports import blocks
    from utils.reports.content import build_report_document
    doc = build_report_document(U._eng(None), _layout_dc(), [], [], extras={"reports": ISSUED,
                                                                         "draft_approvals": APPROVALS})
    item = next(b for b in doc.blocks if b.kind == "document_control")
    data = blocks.get("document_control").prepare(doc, item.spec)
    assert data["current"]["status"] == "Final"
    assert data["current"]["approved_by"] == "Pat Approver (December 9, 2026)"
    assert [r["status"] for r in data["history"]] == ["Draft", "Final"]
    assert [(r["version"], r["name"], r["verdict"]) for r in data["reviews"]] == [
        ("0.9", "Rex Reviewer", "Changes requested"), ("0.9", "Quinn Checker", "Approved"),
        ("1.0", "Quinn Checker", "Approved")]
    doc.use_report_identity(draft=True)
    data = blocks.get("document_control").prepare(doc, item.spec)
    assert data["current"]["status"] == "Draft" and data["current"]["approved_by"] == ""


def test_report_status_variable_and_cover():
    from tests import ua_fixtures as U
    from utils.reports import variables
    from utils.reports.word import variables as word_vars
    assert "report.status" in variables.NAMES and "report.status" in {v[0] for v in word_vars.VARIABLES}
    text = U.blk("text", "Intro", content="This is the {{ report.status }} report.")
    assert "This is the Final report." in _pdf([text], False)
    out = _pdf([U.blk("cover", "Cover"), text], True)
    assert "This is the Draft report." in out and "Status Draft" in out


async def test_block_inputs_load_status_reviews_and_draft_approvals(db_session, make_user):
    from models.engagement_report import ReportSource
    from models.evidence import Evidence
    from utils.reports.block_inputs import load_block_inputs
    from tests import ua_fixtures as U
    author, ann, bob = await make_user(full_name="Ada Lead"), await make_user(full_name="Ann R"), await make_user(full_name="Bob R")
    eng = await _make_engagement(db_session)

    async def rep(status, at, **kw):
        ev = Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, filename=f"k/{uuid.uuid4().hex}",
                      original_filename="r.pdf", file_path="k", file_size=1, mime_type="application/pdf")
        db_session.add(ev)
        await db_session.flush()
        r = EngagementReport(id=str(uuid.uuid4()), engagement_id=eng.id, evidence_id=ev.id,
                             source=ReportSource.GENERATED, format="pdf", issued_at=at, issued_by=author.id,
                             created_by=author.id, issue_status=status, version=kw.pop("version", None), **kw)
        db_session.add(r)
        await db_session.flush()
        return r
    d1 = await rep("DRAFT", datetime(2026, 12, 1), version="0.9")
    await rep("FINAL", datetime(2026, 12, 5), version="1.0", approved_from_id=d1.id,
              approvals=[{"reviewer_id": ann.id, "name": "Ann R", "at": "2026-12-03T10:00:00"}])
    d2 = await rep("DRAFT", datetime(2026, 12, 8), version="1.1")
    db_session.add_all([ReportReview(report_id=d1.id, reviewer_id=ann.id, status="APPROVED"),
                        ReportReview(report_id=d2.id, reviewer_id=bob.id, status="APPROVED"),
                        ReportReview(report_id=d2.id, reviewer_id=author.id, status="APPROVED")])  # never counts
    await db_session.flush()
    extras = (await load_block_inputs(db_session, eng, SimpleNamespace(settings=None),
                                      [U.blk("document_control", "DC")]))["extras"]
    assert [(r["version"], r["status"]) for r in extras["reports"]] == [("0.9", "Draft"), ("1.0", "Final"),
                                                                        ("1.1", "Draft")]
    assert extras["reports"][1]["reviews"] == [{"name": "Ann R", "verdict": "Approved", "date": "December 3, 2026"}]
    assert [x["name"] for x in extras["reports"][2]["reviews"]] == ["Bob R"]
    assert [x["name"] for x in extras["draft_approvals"]] == ["Bob R"]


# ── who may issue a final ────────────────────────────────────────────────────

async def test_issuing_a_final_needs_report_finalize(client, db_session, make_user, authenticate_as, mem_storage):
    """report_finalize gates FINAL (review on or off); a draft needs only
    report_generate. Team leads and admins hold it through their role; an
    engagement role holds it once granted."""
    w = await _world(db_session, make_user)
    authenticate_as(w.admin)
    draft = await _save(client, w.eng, w.layout, draft=True, version="0.9")
    final = await _save(client, w.eng, w.layout, draft=False, version="1.0")

    # A member who can issue reports but not finalise: drafts yes, finals no.
    authenticate_as(w.ann)
    st = await _state(client, w.eng)
    assert st["can_finalize"] is False and st["final_allowed"] is False
    assert "report_finalize" in st["final_blocked_reason"]
    r = await _issue(client, w.eng, final, status="FINAL")
    assert r.status_code == 403 and "report_finalize" in r.text
    assert (await _report(db_session, final)).issued_at is None
    assert (await _issue(client, w.eng, draft, status="DRAFT")).status_code == 200

    # A team lead has it through their role, with no grant.
    lead = await make_user(role="team_lead")
    authenticate_as(lead)
    st = await _state(client, w.eng)
    assert st["can_finalize"] is True and st["final_allowed"] is True

    # Granted to an engagement role: its members can issue the final.
    finalizer = await _make_engagement_role(db_session, [
        Permission.REPORT_GENERATE.value, Permission.EVIDENCE_VIEW.value, Permission.REPORT_FINALIZE.value])
    fin = await make_user(role="operator")
    await _assign(db_session, fin, SimpleNamespace(id=w.eng), finalizer)
    authenticate_as(fin)
    r = await _issue(client, w.eng, final, status="FINAL")
    assert r.status_code == 200, r.text
    assert r.json()["report"]["issue_status"] == "FINAL"


async def test_preflight_warns_a_final_copy_the_caller_cannot_issue(client, db_session, make_user, authenticate_as,
                                                                    mem_storage):
    w = await _world(db_session, make_user)
    body = {"engagement_id": w.eng, "layout_id": w.layout, "report_format": "pdf", "draft": False}
    authenticate_as(w.ann)
    kinds = [x["kind"] for x in (await client.post("/reports/preflight", json=body)).json()["warnings"]]
    assert "final_blocked" in kinds
    authenticate_as(w.admin)
    kinds = [x["kind"] for x in (await client.post("/reports/preflight", json=body)).json()["warnings"]]
    assert "final_blocked" not in kinds
