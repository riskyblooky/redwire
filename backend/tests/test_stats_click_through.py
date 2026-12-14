"""The list filters the Stats page links into, checked against the Stats
numbers they reproduce: the test-case created range, the engagements
list's status / type / client / created filters (scoping unchanged), the
findings created_by_id filter, the ids the engagement metrics carry, and
saved views on the engagements list."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest

from models.engagement import EngagementStatus
from models.finding import Severity
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding, _make_testcase

NOON = datetime.utcnow().replace(hour=12, minute=0, second=0, microsecond=0)


def day(n: int) -> str:
    return (NOON - timedelta(days=n)).date().isoformat()


def _ok(r):
    assert r.status_code == 200, r.text
    return r.json()


# ── Test cases: created_after / created_before ──────────────────────

async def test_testcase_created_range_is_inclusive_days(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    e = await _make_engagement(db_session)
    for n in (0, 1, 3):
        tc = await _make_testcase(db_session, e.id, title=f"d{n}")
        tc.created_at = NOON - timedelta(days=n)
        tc.category = "web" if n else "net"
        tc.is_executed = n != 3
        tc.detection_result = "DETECTED" if n == 1 else "NOT_ASSESSED"
    await db_session.commit()

    async def titles(params):
        return sorted(t["title"] for t in _ok(await client.get("/testcases", params={"engagement_id": e.id, **params}))["items"])

    assert await titles({"created_before": day(1)}) == ["d1", "d3"]
    assert await titles({"created_after": day(1), "created_before": day(0)}) == ["d0", "d1"]
    assert await titles({"created_after": day(3), "created_before": day(3)}) == ["d3"]
    assert (await client.get("/testcases", params={"created_before": "yesterday"})).status_code == 422

    # /stats/testcase-stats counts the same window: its category and
    # detection numbers are the list's with created range + category /
    # result / detection.
    stats = _ok(await client.get("/stats/testcase-stats", params={
        "engagement_id": e.id, "start_date": day(1), "end_date": day(0)}))
    window = {"created_after": day(1), "created_before": day(0)}
    web = next(c for c in stats["by_category"] if c["category"] == "web")
    assert web["total"] == len(await titles({**window, "category": "web"})) == 1
    assert web["executed"] == len(await titles({**window, "category": "web", "result": ["passed", "failed", "no_result"]})) == 1
    detected = next(d for d in stats["by_detection"] if d["result"] == "DETECTED")
    assert detected["count"] == len(await titles({**window, "detection": "DETECTED"})) == 1


# ── Engagements list filters ────────────────────────────────────────

@pytest.fixture
async def eng_world(db_session):
    """Client P with sub-client C and an unrelated client O. Engagements:
    p1 (P, IN_PROGRESS, Red Team, created today), p2 (P, COMPLETED,
    Pentest, created 3 days ago), c1 (C, IN_PROGRESS, Pentest, today),
    o1 (O, IN_PROGRESS, today), pp (P, PROPOSED, today)."""
    from models.client import Client
    parent = Client(id=str(uuid.uuid4()), name=f"P {uuid.uuid4().hex[:6]}")
    db_session.add(parent)
    await db_session.flush()
    child = Client(id=str(uuid.uuid4()), name=f"C {uuid.uuid4().hex[:6]}", parent_id=parent.id)
    other = Client(id=str(uuid.uuid4()), name=f"O {uuid.uuid4().hex[:6]}")
    db_session.add_all([child, other])
    await db_session.flush()

    async def eng(c, status, etype, days_ago=0):
        return await _make_engagement(db_session, client_id=c.id, client_name=c.name, status=status,
                                      engagement_type=etype, created_at=NOON - timedelta(days=days_ago))
    engs = {
        "p1": await eng(parent, EngagementStatus.IN_PROGRESS, "Red Team"),
        "p2": await eng(parent, EngagementStatus.COMPLETED, "Pentest", 3),
        "c1": await eng(child, EngagementStatus.IN_PROGRESS, "Pentest"),
        "o1": await eng(other, EngagementStatus.IN_PROGRESS, "Red Team"),
        "pp": await eng(parent, EngagementStatus.PROPOSED, "Red Team"),
    }
    await db_session.commit()
    return {"parent": parent, "child": child, "other": other, "engs": engs}


def _eids(r):
    return {e["id"] for e in _ok(r)["items"]}


async def test_engagement_client_filter_with_descendants(client, make_user, authenticate_as, eng_world):
    authenticate_as(await make_user(role="admin"))
    e = {k: v.id for k, v in eng_world["engs"].items()}
    pid = eng_world["parent"].id
    assert _eids(await client.get("/engagements", params={"client_id": pid})) == {e["p1"], e["p2"], e["c1"]}
    assert _eids(await client.get("/engagements", params={"client_id": pid, "include_descendants": "false"})) == {e["p1"], e["p2"]}
    assert _eids(await client.get("/engagements", params={"client_id": [eng_world["child"].id, eng_world["other"].id]})) == {e["c1"], e["o1"]}
    assert _eids(await client.get("/engagements", params={"client_id": pid, "include_proposed": "true"})) == {
        e["p1"], e["p2"], e["c1"], e["pp"]}
    assert (await client.get("/engagements", params={"client_id": str(uuid.uuid4())})).status_code == 404


async def test_engagement_status_type_and_created_filters(client, make_user, authenticate_as, eng_world):
    authenticate_as(await make_user(role="admin"))
    e = {k: v.id for k, v in eng_world["engs"].items()}
    scope = {"client_id": [eng_world["parent"].id, eng_world["other"].id]}
    get = lambda **p: client.get("/engagements", params={**scope, **p})  # noqa: E731
    assert _eids(await get(status="COMPLETED")) == {e["p2"]}
    assert _eids(await get(status=["COMPLETED", "IN_PROGRESS"])) == {e["p1"], e["p2"], e["c1"], e["o1"]}
    assert (await get(status="BOGUS")).status_code == 422
    assert _eids(await get(type="Pentest")) == {e["p2"], e["c1"]}
    assert _eids(await get(type=["Pentest", "Red Team"])) == {e["p1"], e["p2"], e["c1"], e["o1"]}
    assert (await get(type="x" * 101)).status_code == 422
    # Whole UTC days, both inclusive.
    assert _eids(await get(created_after=day(0))) == {e["p1"], e["c1"], e["o1"]}
    assert _eids(await get(created_before=day(1))) == {e["p2"]}
    assert _eids(await get(created_after=day(3), created_before=day(3))) == {e["p2"]}
    # PROPOSED stays out unless asked for, a status filter included.
    assert _eids(await get(status="PROPOSED")) == set()
    assert _eids(await get(status="PROPOSED", include_proposed="true")) == {e["pp"]}


async def test_engagement_client_filter_keeps_scoping(client, db_session, make_user, authenticate_as, eng_world):
    """A member on p1 only, with access to client P: the client filter
    narrows their list and never widens it."""
    from models.associations import ClientUserAccess
    member = await make_user()
    role = await _make_engagement_role(db_session, ["engagement_view"])
    await _assign(db_session, member, eng_world["engs"]["p1"], role)
    db_session.add(ClientUserAccess(client_id=eng_world["parent"].id, user_id=member.id))
    await db_session.commit()
    authenticate_as(member)
    p1 = eng_world["engs"]["p1"].id
    assert _eids(await client.get("/engagements")) == {p1}
    assert _eids(await client.get("/engagements", params={"client_id": eng_world["parent"].id})) == {p1}
    assert (await client.get("/engagements", params={"client_id": eng_world["other"].id})).status_code == 404


async def test_engagement_pipeline_and_metrics_match_the_list(client, make_user, authenticate_as, eng_world):
    """The pipeline bar (engagements created in the range, the end day
    included) and the by-client / per-engagement rows carry what the
    list filters need to reproduce them."""
    authenticate_as(await make_user(role="admin"))
    e = eng_world["engs"]
    pid = eng_world["parent"].id
    window = {"start_date": day(0), "end_date": day(0)}
    pipeline = _ok(await client.get("/stats/engagement-status", params={**window, "client_id": pid}))
    counts = {row["status"]: row["count"] for row in pipeline["distribution"]}
    assert counts == {"IN_PROGRESS": 2, "PROPOSED": 1}, "created today counts: the end day is whole"
    listed = _ok(await client.get("/engagements", params={
        "client_id": pid, "status": "IN_PROGRESS", "created_after": day(0), "created_before": day(0)}))
    assert listed["total"] == 2

    metrics = _ok(await client.get("/stats/engagement-metrics", params={"start_date": day(3), "end_date": day(0)}))
    per = {row["engagement_id"]: row for row in metrics["per_engagement"]}
    assert per[e["p1"].id]["engagement"] == e["p1"].name
    by_client = {row["client_id"]: row for row in metrics["by_client"] if row["client_id"]}
    if pid in by_client:  # top 10 only; other tests' clients may crowd it out
        assert by_client[pid]["count"] == 3 and by_client[pid]["client"] == eng_world["parent"].name
        listed = _ok(await client.get("/engagements", params={
            "client_id": pid, "include_descendants": "false", "include_proposed": "true",
            "created_after": day(3), "created_before": day(0)}))
        assert listed["total"] == 3


# ── Findings: created_by_id ─────────────────────────────────────────

async def test_findings_created_by_id(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    alice, bob = await make_user(), await make_user()
    e = await _make_engagement(db_session)
    await _make_finding(db_session, e, title="a-today", created_by=alice.id, created_at=NOON, severity=Severity.CRITICAL)
    await _make_finding(db_session, e, title="a-old", created_by=alice.id, created_at=NOON - timedelta(days=10))
    await _make_finding(db_session, e, title="b", created_by=bob.id, created_at=NOON)
    await db_session.commit()
    authenticate_as(admin)

    async def titles(**params):
        return sorted(f["title"] for f in _ok(await client.get("/findings", params={"engagement_id": e.id, **params}))["items"])

    assert await titles(created_by_id=alice.id) == ["a-old", "a-today"]
    assert await titles(created_by_id=[alice.id, bob.id]) == ["a-old", "a-today", "b"]
    assert await titles(created_by_id=alice.id, created_after=day(1)) == ["a-today"]
    assert await titles(created_by_id=str(uuid.uuid4())) == []
    too_many = [str(uuid.uuid4()) for _ in range(101)]
    assert (await client.get("/findings", params={"created_by_id": too_many})).status_code == 422

    # The Operators tab's per-operator count is that list (created in range).
    ops = _ok(await client.get("/stats/operator-performance", params={"start_date": day(1), "end_date": day(0)}))
    row = next(o for o in ops["operators"] if o["user_id"] == alice.id)
    assert row["total_findings"] == 1 and row["critical"] == 1


# ── Saved views on the engagements list ─────────────────────────────

async def test_saved_views_accept_engagements(client, make_user, authenticate_as):
    authenticate_as(await make_user())
    r = await client.post("/saved-views", json={"resource": "engagements", "name": "Active", "query": "status=IN_PROGRESS"})
    assert r.status_code == 201, r.text
    listed = _ok(await client.get("/saved-views", params={"resource": "engagements"}))
    assert [v["name"] for v in listed["items"]] == ["Active"]
    assert (await client.post("/saved-views", json={"resource": "clients", "name": "x"})).status_code == 422
