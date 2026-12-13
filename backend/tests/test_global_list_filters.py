"""The global Findings / Test Cases / Assets lists' engagement and client
filters (repeatable engagement_id, client_id with sub-clients), the
multi-value test-case result filter, and the Engagement / Client columns.

The client filter only narrows: a member sees the client's engagements
they can view and nothing else, and a client they can't see is a 404."""

from __future__ import annotations

import uuid

import pytest

from models.finding import Severity
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding, _make_testcase


def _ids(r):
    assert r.status_code == 200, r.text
    return {row["engagement_id"] for row in r.json()["items"]}


@pytest.fixture
async def world(db_session):
    """Client P with sub-client C, an unrelated client O; one engagement
    each, plus a second engagement of P ("hidden") the member isn't on.
    Every engagement has one finding, one test case and one asset."""
    from models.asset import Asset
    from models.client import Client
    parent = Client(id=str(uuid.uuid4()), name=f"Parent {uuid.uuid4().hex[:6]}")
    db_session.add(parent)
    await db_session.flush()
    child = Client(id=str(uuid.uuid4()), name=f"Child {uuid.uuid4().hex[:6]}", parent_id=parent.id)
    other = Client(id=str(uuid.uuid4()), name=f"Other {uuid.uuid4().hex[:6]}")
    db_session.add_all([child, other])
    await db_session.flush()
    engs = {
        "p": await _make_engagement(db_session, client_id=parent.id, client_name=parent.name),
        "c": await _make_engagement(db_session, client_id=child.id, client_name=child.name),
        "o": await _make_engagement(db_session, client_id=other.id, client_name=other.name),
        "hidden": await _make_engagement(db_session, client_id=parent.id, client_name=parent.name),
        "free": await _make_engagement(db_session, client_name="Free-text Co"),
    }
    for key, e in engs.items():
        await _make_finding(db_session, e, title=f"f-{key}", severity=Severity.CRITICAL if key == "p" else Severity.LOW)
        tc = await _make_testcase(db_session, e.id, title=f"tc-{key}")
        tc.is_executed = key != "o"
        tc.is_successful = {"p": True, "c": False}.get(key)
        db_session.add(Asset(id=str(uuid.uuid4()), engagement_id=e.id, name=f"a-{key}", asset_type="Host",
                             identifier=f"10.0.0.{len(key)}-{key}", is_pwned=key == "c"))
    await db_session.commit()
    return {"parent": parent, "child": child, "other": other, "engs": engs}


@pytest.fixture
async def member(db_session, make_user, world):
    """An operator with access to client P who is on P's and C's
    engagements (not "hidden") with every view permission."""
    from models.associations import ClientUserAccess
    user = await make_user()
    role = await _make_engagement_role(db_session, ["engagement_view", "finding_view", "testcase_view", "asset_view"])
    for key in ("p", "c"):
        await _assign(db_session, user, world["engs"][key], role)
    db_session.add(ClientUserAccess(client_id=world["parent"].id, user_id=user.id))
    await db_session.commit()
    return user


LISTS = ("/findings", "/testcases", "/assets")


@pytest.mark.parametrize("path", LISTS)
async def test_client_filter_includes_sub_clients(path, client, make_user, authenticate_as, world):
    authenticate_as(await make_user(role="admin"))
    e = {k: v.id for k, v in world["engs"].items()}
    pid = world["parent"].id
    assert _ids(await client.get(path, params={"client_id": pid})) == {e["p"], e["c"], e["hidden"]}
    assert _ids(await client.get(path, params={"client_id": pid, "include_descendants": "false"})) == {e["p"], e["hidden"]}
    assert _ids(await client.get(path, params={"client_id": world["child"].id})) == {e["c"]}
    assert _ids(await client.get(path, params={"client_id": [world["child"].id, world["other"].id]})) == {e["c"], e["o"]}
    # Combined with an engagement filter: both apply.
    assert _ids(await client.get(path, params={"client_id": pid, "engagement_id": e["o"]})) == set()
    r = await client.get(path, params={"client_id": str(uuid.uuid4())})
    assert r.status_code == 404


@pytest.mark.parametrize("path", LISTS)
async def test_engagement_filter_repeats(path, client, make_user, authenticate_as, world):
    authenticate_as(await make_user(role="admin"))
    e = {k: v.id for k, v in world["engs"].items()}
    assert _ids(await client.get(path, params={"engagement_id": [e["p"], e["o"]]})) == {e["p"], e["o"]}
    assert _ids(await client.get(path, params={"engagement_id": e["c"]})) == {e["c"]}, "one value still works"
    too_many = [str(uuid.uuid4()) for _ in range(101)]
    assert (await client.get(path, params={"engagement_id": too_many})).status_code == 422


@pytest.mark.parametrize("path", LISTS)
async def test_rows_carry_engagement_and_client(path, client, make_user, authenticate_as, world):
    authenticate_as(await make_user(role="admin"))
    engs = world["engs"]
    rows = {r["engagement_id"]: r for r in (await client.get(path, params={
        "engagement_id": [engs["c"].id, engs["free"].id]})).json()["items"]}
    assert rows[engs["c"].id]["engagement_name"] == engs["c"].name
    assert rows[engs["c"].id]["client_id"] == world["child"].id
    assert rows[engs["c"].id]["client_name"] == world["child"].name
    # No linked client: the engagement's free-text client name.
    assert rows[engs["free"].id]["client_id"] is None
    assert rows[engs["free"].id]["client_name"] == "Free-text Co"


@pytest.mark.parametrize("path", LISTS)
async def test_scoping_holds_while_filtering(path, client, authenticate_as, world, member):
    authenticate_as(member)
    e = {k: v.id for k, v in world["engs"].items()}
    # The client covers "hidden" too, but the member can't view it.
    assert _ids(await client.get(path, params={"client_id": world["parent"].id})) == {e["p"], e["c"]}
    assert _ids(await client.get(path)) == {e["p"], e["c"]}
    # A client the member has no access to is a 404, not an empty list.
    assert (await client.get(path, params={"client_id": world["other"].id})).status_code == 404
    # Naming an engagement they can't view is a 403, even next to one they can.
    assert (await client.get(path, params={"engagement_id": [e["p"], e["hidden"]]})).status_code == 403


async def test_findings_filters_combine(client, make_user, authenticate_as, world):
    authenticate_as(await make_user(role="admin"))
    e = world["engs"]
    r = await client.get("/findings", params={"client_id": world["parent"].id, "severity": "CRITICAL"})
    assert _ids(r) == {e["p"].id} and r.headers["X-Total-Count"] == "1"


async def test_testcase_result_filter_is_multi_value(client, make_user, authenticate_as, world):
    authenticate_as(await make_user(role="admin"))
    e = {k: v.id for k, v in world["engs"].items()}
    scope = {"engagement_id": [e["p"], e["c"], e["o"], e["hidden"]]}
    assert _ids(await client.get("/testcases", params={**scope, "result": "passed"})) == {e["p"]}
    assert _ids(await client.get("/testcases", params={**scope, "result": "failed"})) == {e["c"]}
    assert _ids(await client.get("/testcases", params={**scope, "result": "not_run"})) == {e["o"]}
    assert _ids(await client.get("/testcases", params={**scope, "result": "no_result"})) == {e["hidden"]}
    assert _ids(await client.get("/testcases", params={**scope, "result": ["passed", "not_run"]})) == {e["p"], e["o"]}
    assert (await client.get("/testcases", params={"result": "maybe"})).status_code == 422


async def test_asset_type_and_pwned_with_client(client, make_user, authenticate_as, world):
    authenticate_as(await make_user(role="admin"))
    e = world["engs"]
    pid = world["parent"].id
    assert _ids(await client.get("/assets", params={"client_id": pid, "is_pwned": "true"})) == {e["c"].id}
    assert _ids(await client.get("/assets", params={"client_id": pid, "asset_type": ["Host"], "is_pwned": "false"})) == {
        e["p"].id, e["hidden"].id}


async def test_findings_created_range_is_inclusive_days(client, db_session, make_user, authenticate_as):
    """created_after / created_before are whole UTC days, both inclusive:
    the window the dashboard's date-ranged finding charts count."""
    from datetime import datetime, timedelta
    authenticate_as(await make_user(role="admin"))
    e = await _make_engagement(db_session)
    today = datetime.utcnow().replace(hour=12, minute=0, second=0, microsecond=0)
    for days in (0, 1, 3):
        await _make_finding(db_session, e, title=f"d{days}", created_at=today - timedelta(days=days))
    await db_session.commit()
    day = lambda n: (today - timedelta(days=n)).date().isoformat()  # noqa: E731

    def titles(r):
        assert r.status_code == 200, r.text
        return sorted(f["title"] for f in r.json()["items"])

    base = {"engagement_id": e.id}
    assert titles(await client.get("/findings", params={**base, "created_before": day(1)})) == ["d1", "d3"]
    assert titles(await client.get("/findings", params={**base, "created_after": day(1), "created_before": day(0)})) == ["d0", "d1"]
    assert titles(await client.get("/findings", params={**base, "created_after": day(3), "created_before": day(3)})) == ["d3"]
    # The severity chart counts the same window, today included.
    r = await client.get("/stats/severity-distribution", params={"engagement_id": e.id, "start_date": day(1), "end_date": day(0)})
    assert sum(row["count"] for row in r.json()["distribution"]) == 2
