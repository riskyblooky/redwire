"""Configurable finding statuses (docs/configurable-statuses.md, step 2):
the admin API's guardrails, and behaviour following the roles in the table
rather than the status keys."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from models.finding import Finding, FindingStatus
from models.permission import Permission
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding


async def _admin(make_user, authenticate_as):
    u = await make_user(role="admin")
    authenticate_as(u)
    return u


async def _author(db_session, make_user, eng):
    author = await make_user(role="operator")
    role = await _make_engagement_role(db_session, [
        Permission.ENGAGEMENT_VIEW.value, Permission.FINDING_VIEW.value, Permission.FINDING_EDIT.value,
        Permission.FINDING_CREATE.value,
    ])
    await _assign(db_session, author, eng, role)
    return author


# ── Reading ──

async def test_any_user_reads_the_catalog_without_usage(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    r = await client.get("/finding-statuses")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [s["key"] for s in body["statuses"]][:3] == ["OPEN", "IN_REVIEW", "VERIFIED"]
    assert {s["usage"] for s in body["statuses"]} == {None}
    roles = {x["role"]: x for x in body["roles"]}
    assert roles["evidence_locked"]["security"] and roles["initial"]["cardinality"] == "one"


async def test_admin_sees_usage(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    await _make_finding(db_session, eng, status=FindingStatus.IN_REVIEW)
    await _admin(make_user, authenticate_as)
    st = {s["key"]: s for s in (await client.get("/finding-statuses")).json()["statuses"]}
    assert st["IN_REVIEW"]["usage"] == 1 and st["WITHDRAWN"]["usage"] == 0


async def test_writes_need_manage_site_settings(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    assert (await client.post("/finding-statuses", json={"label": "Nope"})).status_code == 403
    assert (await client.put("/finding-statuses/OPEN", json={"label": "Nope"})).status_code == 403
    assert (await client.delete("/finding-statuses/WITHDRAWN")).status_code == 403


# ── Writing ──

async def test_create_derives_an_immutable_key(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.post("/finding-statuses", json={"label": "Needs retest!", "color": "#123456"})
    assert r.status_code == 201, r.text
    assert r.json()["key"] == "NEEDS_RETEST" and r.json()["sort_order"] == 9
    r = await client.post("/finding-statuses", json={"label": "Needs retest"})
    assert r.json()["key"] == "NEEDS_RETEST_2"
    r = await client.post("/finding-statuses", json={"key": "OPEN", "label": "Dup"})
    assert r.status_code == 409


async def test_rename_keeps_the_key_and_findings(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng, status=FindingStatus.VERIFIED)
    await _admin(make_user, authenticate_as)
    r = await client.put("/finding-statuses/VERIFIED", json={"label": "Validated", "color": "#abcdef"})
    assert r.status_code == 200 and r.json()["key"] == "VERIFIED" and r.json()["label"] == "Validated"
    assert (await client.get(f"/findings/{f.id}")).json()["status"] == "VERIFIED"


@pytest.mark.parametrize("key,roles,msg", [
    ("VERIFIED", ["no_self_attest", "evidence_locked"], "needs_peer_review"),
    ("OPEN", ["outstanding"], "initial"),
    ("WITHDRAWN", ["excluded", "fixed"], "must also be 'resolved'"),  # 'fixed' moves here
    ("CLOSED", ["no_self_attest", "fixed"], "resolved"),
    ("OPEN", ["initial", "outstanding", "bogus"], "Unknown role"),
])
async def test_role_changes_that_break_an_invariant_are_refused(client, make_user, authenticate_as, key, roles, msg):
    await _admin(make_user, authenticate_as)
    r = await client.put(f"/finding-statuses/{key}", json={"roles": roles})
    assert r.status_code == 400 and msg in r.json()["detail"], r.text


async def test_null_on_a_required_field_is_refused(client, make_user, authenticate_as):
    """null clears nothing here (every field is required): it's a 400, not silently ignored."""
    await _admin(make_user, authenticate_as)
    r = await client.put("/finding-statuses/VERIFIED", json={"color": None})
    assert r.status_code == 400 and "color" in r.json()["detail"]


async def test_reorder(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    keys = [s["key"] for s in (await client.get("/finding-statuses")).json()["statuses"]]
    assert (await client.put("/finding-statuses/order", json={"keys": keys[:-1]})).status_code == 400
    r = await client.put("/finding-statuses/order", json={"keys": list(reversed(keys))})
    assert r.status_code == 200, r.text
    assert [s["key"] for s in (await client.get("/finding-statuses")).json()["statuses"]] == list(reversed(keys))


# ── Deleting ──

async def test_security_status_cant_be_deleted(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.delete("/finding-statuses/VERIFIED")
    assert r.status_code == 409 and "needs_peer_review" in r.json()["detail"]


async def test_required_role_holder_cant_be_deleted(client, make_user, authenticate_as):
    await _admin(make_user, authenticate_as)
    r = await client.delete("/finding-statuses/OPEN")  # the only 'initial'
    assert r.status_code == 400 and "initial" in r.json()["detail"]


async def test_delete_in_use_needs_a_target(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng, status=FindingStatus.WITHDRAWN)
    fid = f.id
    await _admin(make_user, authenticate_as)
    r = await client.delete("/finding-statuses/WITHDRAWN")
    assert r.status_code == 409 and "1 finding" in r.json()["detail"]
    # Moving into a peer-review status would skip the approvals.
    r = await client.delete("/finding-statuses/WITHDRAWN?move_to=VERIFIED")
    assert r.status_code == 400
    r = await client.delete("/finding-statuses/WITHDRAWN?move_to=CLOSED")
    assert r.status_code == 204, r.text
    assert (await db_session.execute(select(Finding.status).where(Finding.id == fid))).scalar_one() == "CLOSED"
    keys = [s["key"] for s in (await client.get("/finding-statuses")).json()["statuses"]]
    assert "WITHDRAWN" not in keys


async def test_resolved_role_sets_and_clears_closed_at(client, db_session, make_user, authenticate_as):
    """Giving a status 'resolved' closes its findings (as of when they
    entered it), so trends and MTTR count them; removing it reopens them."""
    from datetime import datetime
    await _admin(make_user, authenticate_as)
    key = (await client.post("/finding-statuses", json={"label": "Risk accepted"})).json()["key"]
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    entered = datetime(2026, 11, 1, 9, 30)
    fid = f.id
    from sqlalchemy import update
    await db_session.execute(update(Finding).where(Finding.id == fid)
                             .values(status=key, status_changed_at=entered, closed_at=None))
    await db_session.flush()
    r = await client.put(f"/finding-statuses/{key}", json={"roles": ["resolved"]})
    assert r.status_code == 200, r.text
    assert (await db_session.execute(select(Finding.closed_at).where(Finding.id == fid))).scalar_one() == entered
    r = await client.put(f"/finding-statuses/{key}", json={"roles": []})
    assert r.status_code == 200, r.text
    assert (await db_session.execute(select(Finding.closed_at).where(Finding.id == fid))).scalar_one() is None


# ── Behaviour follows the roles ──

async def test_unknown_status_is_refused_on_update(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    await _admin(make_user, authenticate_as)
    r = await client.put(f"/findings/{f.id}", json={"status": "NOPE"})
    assert r.status_code == 400


async def test_new_findings_start_in_the_configured_initial_status(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    await _admin(make_user, authenticate_as)
    assert (await client.post("/finding-statuses", json={"label": "Triage", "roles": ["outstanding"]})).status_code == 201
    # Dropping 'initial' leaves none: refused.
    assert (await client.put("/finding-statuses/OPEN", json={"roles": ["outstanding"]})).status_code == 400
    # Giving it to Triage moves it off Draft in the same write.
    r = await client.put("/finding-statuses/TRIAGE", json={"roles": ["outstanding", "initial"]})
    assert r.status_code == 200, r.text
    st = {s["key"]: s for s in (await client.get("/finding-statuses")).json()["statuses"]}
    assert st["OPEN"]["roles"] == ["outstanding"] and "initial" in st["TRIAGE"]["roles"]
    r = await client.post("/findings", json={"engagement_id": eng.id, "title": "t", "description": "d",
                                            "severity": "LOW"})
    assert r.status_code in (200, 201), r.text
    assert r.json()["status"] == "TRIAGE"


async def test_evidence_lock_follows_the_role(client, db_session, make_user, authenticate_as):
    """Reported is evidence-locked by default; moving the role off it
    unlocks it, with no status named in code."""
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng, status=FindingStatus.REPORTED)
    from routers.evidence import assert_finding_accepts_evidence
    from fastapi import HTTPException
    user = await _admin(make_user, authenticate_as)
    with pytest.raises(HTTPException) as e:
        await assert_finding_accepts_evidence(db_session, f.id, user, "upload")
    assert e.value.status_code == 409 and "Reported" in e.value.detail
    r = await client.put("/finding-statuses/REPORTED", json={"roles": ["no_self_attest"]})
    assert r.status_code == 200, r.text
    await assert_finding_accepts_evidence(db_session, f.id, user, "upload")


async def test_self_attest_follows_the_role(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    author = await _author(db_session, make_user, eng)
    f = await _make_finding(db_session, eng, created_by=author.id, status=FindingStatus.OPEN)
    fid = f.id
    db_session.expunge_all()
    authenticate_as(author)
    r = await client.put(f"/findings/{fid}", json={"status": "RISK_ACCEPTED"})
    assert r.status_code == 200, r.text  # Risk Accepted isn't no_self_attest by default
    r = await client.put(f"/findings/{fid}", json={"status": "REPORTED"})
    assert r.status_code == 403 and "Reported" in r.json()["detail"]


async def test_withdrawn_findings_are_left_out_of_dashboard_totals(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    await _make_finding(db_session, eng, status=FindingStatus.OPEN)
    await _make_finding(db_session, eng, status=FindingStatus.WITHDRAWN)
    await _admin(make_user, authenticate_as)
    r = await client.get(f"/analytics/dashboard-stats?engagement_id={eng.id}")
    assert r.status_code == 200, r.text
    body = r.json()["findings"]
    assert body["total"] == 1
    by_status = {s["status"]: s["count"] for s in body["status_breakdown"]}
    assert by_status["WITHDRAWN"] == 1 and by_status["OPEN"] == 1
