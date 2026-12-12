"""Close times: every path that moves a finding's status stamps
status_changed_at / closed_at through utils/record_lifecycle, test cases get
executed_at when a result is first recorded, and a finding created from a
template remembers it (source_template_id)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from models.associations import FindingAsset
from models.asset import Asset
from models.finding import Finding, Severity
from models.finding_status import FindingStatusDef
from models.finding_template import FindingTemplate
from models.template_status import TemplateStatus
from models.testcase import TestCase as CaseRow
from utils.record_lifecycle import (
    fill_missing_close_times, finding_status_move_values, set_finding_status, stamp_testcase_execution,
)
from utils.status_roles import DEFAULT_FINDING_STATUSES as S
from tests.factories import _make_engagement, _make_finding, _make_testcase


# ── the helper itself ────────────────────────────────────────────────────

def test_create_in_a_resolved_status_is_closed_at_once():
    f = Finding()
    now = datetime(2026, 1, 1)
    assert set_finding_status(f, "CLOSED", S, now=now, is_new=True)
    assert (f.status, f.status_changed_at, f.closed_at) == ("CLOSED", now, now)

    g = Finding()
    set_finding_status(g, "OPEN", S, now=now, is_new=True)
    assert (g.status_changed_at, g.closed_at) == (now, None)


def test_transitions():
    f = Finding()
    t0, t1, t2, t3 = (datetime(2026, 1, d) for d in (1, 2, 3, 4))
    set_finding_status(f, "OPEN", S, now=t0, is_new=True)
    assert not set_finding_status(f, "OPEN", S, now=t1)  # no change, nothing stamped
    assert f.status_changed_at == t0

    set_finding_status(f, "CLOSED", S, now=t1)
    assert (f.status_changed_at, f.closed_at) == (t1, t1)
    # Resolved → resolved keeps the first close.
    set_finding_status(f, "RISK_ACCEPTED", S, now=t2)
    assert (f.status_changed_at, f.closed_at) == (t2, t1)
    # Reopening clears it.
    set_finding_status(f, "IN_REVIEW", S, now=t3)
    assert (f.status_changed_at, f.closed_at) == (t3, None)


def test_bulk_move_values():
    now = datetime(2026, 2, 1)
    assert finding_status_move_values("OPEN", "CLOSED", S, now=now) == {
        "status": "CLOSED", "status_changed_at": now, "closed_at": now}
    assert finding_status_move_values("CLOSED", "OPEN", S, now=now) == {
        "status": "OPEN", "status_changed_at": now, "closed_at": None}
    assert finding_status_move_values("CLOSED", "RISK_ACCEPTED", S, now=now) == {
        "status": "RISK_ACCEPTED", "status_changed_at": now}
    assert finding_status_move_values("OPEN", "OPEN", S, now=now) == {"status": "OPEN"}


def test_import_without_timestamps_gets_them_from_the_status():
    upd = datetime(2025, 6, 1)
    f = Finding(status="CLOSED", updated_at=upd, created_at=datetime(2025, 5, 1))
    fill_missing_close_times(f, S)
    assert (f.status_changed_at, f.closed_at) == (upd, upd)
    g = Finding(status="OPEN", closed_at=upd, created_at=datetime(2025, 5, 1))
    fill_missing_close_times(g, S)
    assert g.closed_at is None and g.status_changed_at == datetime(2025, 5, 1)


def test_testcase_execution_stamp():
    t = CaseRow(is_executed=False, detection_result="NOT_ASSESSED")
    stamp_testcase_execution(t)
    assert t.executed_at is None
    t.is_executed = True
    stamp_testcase_execution(t, now=datetime(2026, 1, 1))
    assert t.executed_at == datetime(2026, 1, 1)
    t.detection_result = "DETECTED"
    stamp_testcase_execution(t, now=datetime(2026, 2, 1))
    assert t.executed_at == datetime(2026, 1, 1)  # first recorded, kept
    t.is_executed, t.detection_result = False, "NOT_ASSESSED"
    stamp_testcase_execution(t)
    assert t.executed_at is None


# ── through the API ──────────────────────────────────────────────────────

async def _admin_setup(db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    eng = await _make_engagement(db_session)
    return admin, eng


async def test_create_update_reopen_restore(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_setup(db_session, make_user, authenticate_as)

    r = await client.post("/findings", json={
        "engagement_id": eng.id, "title": "XSS", "description": "d", "severity": "HIGH"})
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["status"] == "OPEN"
    assert created["status_changed_at"] and created["closed_at"] is None
    fid = created["id"]

    r = await client.put(f"/findings/{fid}", json={"status": "CLOSED"})
    assert r.status_code == 200, r.text
    closed = r.json()
    assert closed["closed_at"] and closed["status_changed_at"] == closed["closed_at"]

    # An edit that resends the same status stamps nothing.
    r = await client.put(f"/findings/{fid}", json={"status": "CLOSED", "description": "edited"})
    assert r.json()["closed_at"] == closed["closed_at"]

    r = await client.put(f"/findings/{fid}", json={"status": "OPEN"})
    assert r.status_code == 200, r.text
    assert r.json()["closed_at"] is None

    # Restoring the version taken while it was CLOSED closes it again.
    versions = (await client.get(f"/findings/{fid}/versions")).json()
    # The newest snapshot is the state before the reopen: CLOSED.
    closed_version = max(versions, key=lambda v: v["version"])
    r = await client.post(f"/findings/{fid}/versions/{closed_version['id']}/restore")
    assert r.status_code == 200, r.text
    f = (await db_session.execute(select(Finding).where(Finding.id == fid))).scalar_one()
    await db_session.refresh(f)
    assert f.status == "CLOSED" and f.closed_at is not None


async def test_bulk_move_on_status_delete(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_setup(db_session, make_user, authenticate_as)
    db_session.add(FindingStatusDef(id=str(uuid.uuid4()), key="PARKED", label="Parked",
                                    color="#64748b", sort_order=99, roles=[], report_group="open"))
    await db_session.flush()
    f = await _make_finding(db_session, eng, status="PARKED")

    r = await client.delete("/finding-statuses/PARKED", params={"move_to": "CLOSED"})
    assert r.status_code == 204, r.text
    await db_session.refresh(f)
    assert f.status == "CLOSED" and f.closed_at is not None and f.status_changed_at == f.closed_at


async def test_asset_remediation_is_not_a_status_change(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_setup(db_session, make_user, authenticate_as)
    f = await _make_finding(db_session, eng)
    a = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="h", asset_type="host", identifier="10.0.0.1")
    db_session.add(a)
    await db_session.flush()
    db_session.add(FindingAsset(finding_id=f.id, asset_id=a.id))
    await db_session.flush()

    r = await client.post(f"/findings/{f.id}/assets/{a.id}/remediate")
    assert r.status_code == 200, r.text
    assert r.json()["remediated_at"]
    await db_session.refresh(f)
    assert f.closed_at is None and f.status == "OPEN"

    r = await client.post(f"/findings/{f.id}/assets/{a.id}/reopen")
    assert r.status_code == 200 and r.json()["remediated_at"] is None


async def test_testcase_executed_at(client, db_session, make_user, authenticate_as):
    _, eng = await _admin_setup(db_session, make_user, authenticate_as)
    r = await client.post("/testcases", json={
        "engagement_id": eng.id, "title": "Kerberoast", "category": "Credential Access", "description": "d"})
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    assert r.json()["executed_at"] is None

    r = await client.put(f"/testcases/{tid}", json={"is_executed": True, "is_successful": True})
    assert r.status_code == 200, r.text
    first = r.json()["executed_at"]
    assert first

    r = await client.put(f"/testcases/{tid}", json={"detection_result": "DETECTED"})
    assert r.json()["executed_at"] == first

    # Moving a deleted result's test cases keeps / sets the stamp.
    tc = await _make_testcase(db_session, eng.id, "Other")
    tc.detection_result = "PARTIAL"
    await db_session.flush()
    r = await client.delete("/detection-results/PARTIAL", params={"move_to": "NOT_ASSESSED"})
    assert r.status_code == 204, r.text
    await db_session.refresh(tc)
    assert tc.detection_result == "NOT_ASSESSED" and tc.executed_at is None


async def test_template_id_on_create(client, db_session, make_user, authenticate_as):
    admin, eng = await _admin_setup(db_session, make_user, authenticate_as)
    other = await make_user()
    published = FindingTemplate(id=str(uuid.uuid4()), title="SMB signing", description="d",
                                status=TemplateStatus.PUBLISHED, created_by=other.id)
    draft = FindingTemplate(id=str(uuid.uuid4()), title="Secret draft", description="d",
                            status=TemplateStatus.DRAFT, created_by=other.id)
    db_session.add_all([published, draft])
    await db_session.flush()

    body = {"engagement_id": eng.id, "title": "SMB signing", "description": "d", "severity": "MEDIUM"}
    r = await client.post("/findings", json={**body, "template_id": published.id})
    assert r.status_code == 201, r.text
    assert r.json()["source_template_id"] == published.id

    r = await client.post("/findings", json=body)
    assert r.status_code == 201 and r.json()["source_template_id"] is None

    # A template the caller can't see is refused, not linked. (An admin sees
    # submitted ones for review, not another user's draft.)
    r = await client.post("/findings", json={**body, "template_id": draft.id})
    assert r.status_code == 400, r.text
    r = await client.post("/findings", json={**body, "template_id": str(uuid.uuid4())})
    assert r.status_code == 400, r.text

    # Deleting the template unlinks the finding.
    f = await _make_finding(db_session, eng, source_template_id=published.id)
    await db_session.delete(published)
    await db_session.flush()
    await db_session.refresh(f)
    assert f.source_template_id is None


# ── the migration's backfill ─────────────────────────────────────────────

def _migration():
    import importlib.util
    from pathlib import Path
    path = next(Path(__file__).resolve().parent.parent.glob(
        "alembic/versions/*_ea1395a5e549_*.py"))
    spec = importlib.util.spec_from_file_location("mig_ea1395a5e549", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def test_backfill(db_session):
    from models.version_history import VersionHistory
    eng = await _make_engagement(db_session)
    t = datetime(2025, 1, 1)
    upd = datetime(2025, 9, 9)

    def finding(status, **kw):
        return Finding(id=str(uuid.uuid4()), engagement_id=eng.id, title="f", description="d",
                       severity=Severity.HIGH, status=status, created_at=t, updated_at=upd, **kw)

    # Closed, reopened, closed again: closed_at is the second close.
    reclosed = finding("CLOSED")
    # Closed with no history: falls back to updated_at.
    bare = finding("CLOSED")
    # Open, with a status change in its history.
    reopened = finding("OPEN")
    # Already stamped: left alone.
    stamped = finding("CLOSED", closed_at=datetime(2024, 1, 1), status_changed_at=datetime(2024, 1, 1))
    db_session.add_all([reclosed, bare, reopened, stamped])
    await db_session.flush()

    def vh(f, version, before, at, changed=("status",)):
        return VersionHistory(id=str(uuid.uuid4()), entity_type="finding", entity_id=f.id, version=version,
                              snapshot={"status": before, "title": "f"}, changed_fields=list(changed),
                              created_at=at)
    db_session.add_all([
        vh(reclosed, 1, "OPEN", datetime(2025, 2, 1)),        # OPEN -> CLOSED
        vh(reclosed, 2, "CLOSED", datetime(2025, 3, 1)),      # CLOSED -> IN_REVIEW
        vh(reclosed, 3, "IN_REVIEW", datetime(2025, 4, 1)),   # IN_REVIEW -> CLOSED (the close)
        vh(reclosed, 4, "CLOSED", datetime(2025, 5, 1), changed=("title",)),  # a later edit
        vh(reopened, 1, "OPEN", datetime(2025, 2, 1)),        # OPEN -> CLOSED
        vh(reopened, 2, "CLOSED", datetime(2025, 6, 1)),      # CLOSED -> OPEN
    ])
    tc_done = CaseRow(id=str(uuid.uuid4()), engagement_id=eng.id, title="t", category="c", description="d",
                       is_executed=True, updated_at=upd)
    tc_verdict = CaseRow(id=str(uuid.uuid4()), engagement_id=eng.id, title="t", category="c", description="d",
                          is_executed=False, detection_result="DETECTED", updated_at=upd)
    tc_none = CaseRow(id=str(uuid.uuid4()), engagement_id=eng.id, title="t", category="c", description="d",
                       is_executed=False, updated_at=upd)
    db_session.add_all([tc_done, tc_verdict, tc_none])
    await db_session.flush()

    mod = _migration()
    for _ in range(2):  # idempotent
        await db_session.run_sync(lambda s: mod.backfill(s.connection()))
    for o in (reclosed, bare, reopened, stamped, tc_done, tc_verdict, tc_none):
        await db_session.refresh(o)

    assert reclosed.closed_at == datetime(2025, 4, 1)
    assert reclosed.status_changed_at == datetime(2025, 4, 1)  # the title edit isn't a status change
    assert bare.closed_at == upd and bare.status_changed_at == upd
    assert reopened.closed_at is None and reopened.status_changed_at == datetime(2025, 6, 1)
    assert stamped.closed_at == datetime(2024, 1, 1)
    assert tc_done.executed_at == upd and tc_verdict.executed_at == upd and tc_none.executed_at is None
