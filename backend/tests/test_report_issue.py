"""Issuing a report, and finding numbers that don't move once it is issued.

A saved generated report records the numbers it printed; issuing it makes
them permanent on the findings. Later reports keep them and number new
findings after the highest ever given out (never reusing a deleted
finding's number), in severity order."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from sqlalchemy import select

from models.engagement import Engagement
from models.engagement_report import EngagementReport
from models.finding import Finding, Severity
from models.permission import Permission
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding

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


async def _layout(db, eng):
    from models.report_layout import ReportLayout, ReportSection, SectionType
    layout = ReportLayout(id=str(uuid.uuid4()), engagement_id=eng.id, name="Main")
    db.add(layout)
    await db.flush()
    db.add(ReportSection(id=str(uuid.uuid4()), report_layout_id=layout.id, section_type=SectionType.FINDINGS,
                         title="Findings", sort_order=0))
    await db.flush()
    return layout


async def _finding(db, eng, title, severity, minutes, **kw):
    return await _make_finding(db, eng, title=title, severity=severity, status="OPEN",
                               created_at=T0 + timedelta(minutes=minutes), **kw)


async def _save(client, eng_id, layout_id, **settings):
    # A final copy: a draft (the generate default) is refused at issue.
    settings = {"layout_id": layout_id, "report_format": "pdf", "draft": False, **settings}
    r = await client.post("/reports/save-to-engagement",
                          data={"engagement_id": eng_id, "filename": "Report.pdf", "settings": json.dumps(settings)},
                          files={"file": ("Report.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()["report_id"]


async def _issue(client, eng_id, report_id, **body):
    return await client.post(f"/engagements/{eng_id}/reports/{report_id}/issue", json=body)


async def _markdown_refs(client, eng_id, layout_id) -> list[str]:
    """The finding headings of a Markdown report, in listing order: "F01: Title"."""
    r = await client.post("/reports/generate", json={"engagement_id": eng_id, "layout_id": layout_id,
                                                     "report_format": "markdown"})
    assert r.status_code == 200, r.text
    return [line[4:] for line in r.text.splitlines() if line.startswith("### F")]


async def _numbers(db, eng_id) -> dict:
    rows = (await db.execute(select(Finding.title, Finding.report_number)
                             .where(Finding.engagement_id == eng_id))).all()
    return dict(rows)


def test_numbering_rules():
    from utils.reports.content import finding_refs
    f = lambda i, n=None: SimpleNamespace(id=i, report_number=n)  # noqa: E731
    # Nothing permanent: by position, as before.
    assert finding_refs([f("a"), f("b")]) == {"a": "F01", "b": "F02"}
    # Permanent numbers kept (out of order is fine); new ones after the highest ever.
    assert finding_refs([f("new"), f("a", 2), f("b", 1)], last_number=5) == {"new": "F06", "a": "F02", "b": "F01"}
    # Padded to the widest number, at least two digits.
    assert finding_refs([f("a", 99), f("b")]) == {"a": "F099", "b": "F100"}


async def test_issue_freezes_printed_numbers_and_later_ones_follow(client, db_session, make_user, authenticate_as,
                                                                   mem_storage):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    await _finding(db_session, eng, "High one", Severity.HIGH, 1)
    await _finding(db_session, eng, "Crit one", Severity.CRITICAL, 2)
    med = await _finding(db_session, eng, "Medium one", Severity.MEDIUM, 3)
    eng_id, layout_id, med_id = eng.id, layout.id, med.id
    authenticate_as(admin)

    assert await _markdown_refs(client, eng_id, layout_id) == ["F01: Crit one", "F02: High one", "F03: Medium one"]
    first = await _save(client, eng_id, layout_id)
    rep = (await db_session.execute(select(EngagementReport).where(EngagementReport.id == first))).scalar_one()
    assert sorted(rep.finding_numbers.values()) == [1, 2, 3]

    r = await _issue(client, eng_id, first, label="Final v1.0")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["numbers_fixed"], body["numbers_moved"], body["numbers_kept"]) == (3, 0, 0)
    assert body["report"]["issued_at"] and body["report"]["issued_by"] == admin.id
    assert body["report"]["issued_by_username"] == admin.username
    assert body["report"]["is_pinned"] and body["report"]["label"] == "Final v1.0"
    assert await _numbers(db_session, eng_id) == {"Crit one": 1, "High one": 2, "Medium one": 3}
    crit = (await db_session.execute(select(Finding).where(Finding.title == "Crit one",
                                                           Finding.engagement_id == eng_id)
                                   .execution_options(populate_existing=True))).scalar_one()
    assert crit.report_number_frozen_in == "Final v1.0" and crit.report_number_frozen_at is not None
    # Issued is permanent.
    assert (await _issue(client, eng_id, first)).status_code == 409

    # A new, higher-scored Critical lists first but takes the next number.
    await _finding(db_session, SimpleNamespace(id=eng_id), "Crit two", Severity.CRITICAL, 4, cvss_score=9.8)
    assert await _markdown_refs(client, eng_id, layout_id) == [
        "F04: Crit two", "F01: Crit one", "F02: High one", "F03: Medium one"]
    pre = (await client.post("/reports/preflight", json={"engagement_id": eng_id, "layout_id": layout_id})).json()
    assert (pre["numbers_fixed"], pre["numbers_permanent"], pre["numbers_new"],
            pre["numbers_new_first"], pre["numbers_new_last"]) == (True, 3, 1, "F04", "F04")
    second = await _save(client, eng_id, layout_id)
    body = (await _issue(client, eng_id, second, pin=False)).json()
    assert (body["numbers_fixed"], body["numbers_kept"]) == (1, 3) and not body["report"]["is_pinned"]
    assert (await _numbers(db_session, eng_id))["Crit two"] == 4

    # A deleted finding's number stays a gap.
    assert (await client.delete(f"/findings/{med_id}")).status_code == 204
    await _finding(db_session, SimpleNamespace(id=eng_id), "Low one", Severity.LOW, 5)
    assert await _markdown_refs(client, eng_id, layout_id) == [
        "F04: Crit two", "F01: Crit one", "F02: High one", "F05: Low one"]

    from models.discussion import ActivityLog
    actions = (await db_session.execute(select(ActivityLog.action).where(
        ActivityLog.engagement_id == eng_id, ActivityLog.action == "issued_report"))).scalars().all()
    assert len(actions) == 2


async def test_number_given_out_since_save_moves_to_next_free(client, db_session, make_user, authenticate_as,
                                                              mem_storage):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    x = await _finding(db_session, eng, "X", Severity.HIGH, 1)
    gone = await _finding(db_session, eng, "Gone", Severity.LOW, 2)
    y = await _finding(db_session, eng, "Y", Severity.MEDIUM, 3)
    eng_id, layout_id, x_id, y_id, gone_id = eng.id, layout.id, x.id, y.id, gone.id
    a = await _save(client, eng_id, layout_id, finding_ids=[x_id, gone_id])   # X=F01, Gone=F02
    b = await _save(client, eng_id, layout_id, finding_ids=[y_id])            # Y=F01
    assert (await _issue(client, eng_id, b)).json()["numbers_fixed"] == 1
    # Gone printed as F02 in A, then deleted before A was issued: its number is spent.
    assert (await client.delete(f"/findings/{gone_id}")).status_code == 204
    body = (await _issue(client, eng_id, a)).json()
    assert (body["numbers_fixed"], body["numbers_moved"]) == (1, 1)
    assert await _numbers(db_session, eng_id) == {"Y": 1, "X": 2}
    last = (await db_session.execute(select(Engagement.last_report_number).where(Engagement.id == eng_id))).scalar()
    assert last == 2
    # Next new finding: F03, after every number a client has seen.
    await _finding(db_session, SimpleNamespace(id=eng_id), "Z", Severity.INFO, 4)
    assert (await _markdown_refs(client, eng_id, layout_id))[-1] == "F03: Z"


async def test_issue_needs_report_generate_and_the_right_engagement(client, db_session, make_user, authenticate_as,
                                                                    mem_storage):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    other = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    await _finding(db_session, eng, "One", Severity.HIGH, 1)
    viewer = await make_user(role="operator")
    await _assign(db_session, viewer, eng, await _make_engagement_role(db_session, [Permission.EVIDENCE_VIEW.value]))
    eng_id, other_id, layout_id = eng.id, other.id, layout.id
    authenticate_as(admin)
    rid = await _save(client, eng_id, layout_id)

    authenticate_as(viewer)
    assert (await _issue(client, eng_id, rid)).status_code == 403
    authenticate_as(admin)
    assert (await _issue(client, other_id, rid)).status_code == 404
    assert await _numbers(db_session, eng_id) == {"One": None}


async def test_uploaded_report_is_issued_without_numbers(client, db_session, make_user, authenticate_as,
                                                         mem_storage):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    await _finding(db_session, eng, "One", Severity.HIGH, 1)
    eng_id = eng.id
    r = await client.post(f"/engagements/{eng_id}/reports/upload", data={"label": "Their PDF"},
                          files={"file": ("Outside.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    body = (await _issue(client, eng_id, r.json()["id"])).json()
    assert body["report"]["issued_at"] and body["numbers_fixed"] == 0
    assert await _numbers(db_session, eng_id) == {"One": None}
    assert (await db_session.execute(select(Engagement.last_report_number)
                                     .where(Engagement.id == eng_id))).scalar() is None


async def test_export_import_keeps_numbers(client, db_session, make_user, authenticate_as, mem_storage):
    from tests.transfer_factories import _export, _import
    admin = await make_user(role="admin")
    authenticate_as(admin)
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    await _finding(db_session, eng, "High one", Severity.HIGH, 1)
    await _finding(db_session, eng, "Crit one", Severity.CRITICAL, 2)
    eng_id, layout_id = eng.id, layout.id
    rid = await _save(client, eng_id, layout_id)
    assert (await _issue(client, eng_id, rid, label="Final")).status_code == 200
    db_session.expunge_all()

    new_id = await _import(client, await _export(client, eng_id))
    assert await _numbers(db_session, new_id) == {"Crit one": 1, "High one": 2}
    assert (await db_session.execute(select(Engagement.last_report_number)
                                     .where(Engagement.id == new_id))).scalar() == 2
    rep = (await db_session.execute(select(EngagementReport)
                                    .where(EngagementReport.engagement_id == new_id))).scalar_one()
    assert rep.issued_at is not None and rep.issued_by == admin.id
    new_ids = set((await db_session.execute(select(Finding.id).where(Finding.engagement_id == new_id))).scalars())
    assert set(rep.finding_numbers) == new_ids and sorted(rep.finding_numbers.values()) == [1, 2]
    # Later numbers carry on from the imported ones.
    new_eng = (await db_session.execute(select(Engagement).where(Engagement.id == new_id))).scalar_one()
    await _finding(db_session, new_eng, "Low one", Severity.LOW, 3)
    new_layout = (await db_session.execute(select(EngagementReport.layout_id)
                                           .where(EngagementReport.engagement_id == new_id))).scalar_one()
    assert (await _markdown_refs(client, new_id, new_layout))[-1] == "F03: Low one"


async def test_copying_a_finding_does_not_copy_its_number(client, db_session, make_user, authenticate_as,
                                                          mem_storage):
    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    layout = await _layout(db_session, eng)
    f = await _finding(db_session, eng, "One", Severity.HIGH, 1)
    eng_id, fid = eng.id, f.id
    await _issue(client, eng_id, await _save(client, eng_id, layout.id))
    got = (await client.get(f"/findings/{fid}")).json()
    assert got["report_number"] == 1 and got["report_number_frozen_in"] == "Report.pdf"
    # A copy made from the finding as the API returns it (a client-side
    # duplicate): the number is not an input, so the copy has none.
    copy = {k: v for k, v in got.items() if k in (
        "title", "description", "severity", "engagement_id", "report_number", "report_number_frozen_at",
        "report_number_frozen_in", "cvss_score")}
    copy["title"] = "One (copy)"
    r = await client.post("/findings", json=copy)
    assert r.status_code == 201, r.text
    assert r.json()["report_number"] is None
    # PUT can't set it either.
    r = await client.put(f"/findings/{r.json()['id']}", json={"report_number": 7})
    assert await _numbers(db_session, eng_id) == {"One": 1, "One (copy)": None}
