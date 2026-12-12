"""GET /stats/engagement-types takes ``engagement_id`` like the other
/stats/* charts, so the dashboard's "Scoped: <engagement>" badge is true for
the engagement-types chart too. The membership 403 is unchanged."""

from __future__ import annotations

import uuid

from tests.factories import _assign, _make_engagement, _make_engagement_role


async def test_engagement_types_scoped_to_engagement(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    tag = uuid.uuid4().hex[:6]
    a = await _make_engagement(db_session, engagement_type=f"Alpha {tag}")
    await _make_engagement(db_session, engagement_type=f"Bravo {tag}")

    unscoped = (await client.get("/stats/engagement-types")).json()["types"]
    names = {t["type"] for t in unscoped}
    assert {f"Alpha {tag}", f"Bravo {tag}"} <= names

    scoped = (await client.get("/stats/engagement-types", params={"engagement_id": a.id})).json()["types"]
    assert scoped == [{"type": f"Alpha {tag}", "count": 1}]


async def test_engagement_types_scope_403s_non_member(client, db_session, make_user, authenticate_as):
    op = await make_user(role="operator")
    mine = await _make_engagement(db_session, engagement_type="Mine")
    other = await _make_engagement(db_session, engagement_type="Other")
    role = await _make_engagement_role(db_session, ["finding_view"])
    await _assign(db_session, op, mine, role)
    authenticate_as(op)

    ok = await client.get("/stats/engagement-types", params={"engagement_id": mine.id})
    assert ok.status_code == 200
    assert ok.json()["types"] == [{"type": "Mine", "count": 1}]

    denied = await client.get("/stats/engagement-types", params={"engagement_id": other.id})
    assert denied.status_code == 403
