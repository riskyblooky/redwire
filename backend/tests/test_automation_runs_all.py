"""GET /automations/runs: every visible rule's runs in one list. Org rules
need automation_view; personal rules show to their owner only."""

from __future__ import annotations

from datetime import datetime, timedelta

from models.automation import AutomationRule, AutomationRun
from models.permission import Permission
from tests.factories import _grant


async def _rule_with_run(db, name, status, owner=None, at=None, resource="Finding X"):
    rule = AutomationRule(name=name, trigger_type="created_finding", conditions=[], actions=[],
                          owner_user_id=owner)
    db.add(rule)
    await db.flush()
    db.add(AutomationRun(rule_id=rule.id, trigger_type="created_finding", resource_type="finding",
                         resource_name=resource, started_at=at or datetime.utcnow(),
                         finished_at=at or datetime.utcnow(), status=status, action_results=[]))
    await db.flush()
    return rule


async def test_all_runs_visibility_and_filters(client, db_session, make_user, authenticate_as):
    viewer = await make_user(role="operator")
    await _grant(db_session, viewer, Permission.AUTOMATION_VIEW.value)
    plain = await make_user(role="operator")
    other = await make_user(role="operator")
    now = datetime.utcnow()
    org = await _rule_with_run(db_session, "Org webhook", "FAILED", at=now - timedelta(minutes=5), resource="SQLi")
    mine = await _rule_with_run(db_session, "My ping", "SUCCESS", owner=viewer.id, at=now)
    await _rule_with_run(db_session, "Their ping", "SUCCESS", owner=other.id)
    await _rule_with_run(db_session, "Plain's own", "SKIPPED", owner=plain.id)
    await db_session.commit()

    authenticate_as(viewer)
    r = await client.get("/automations/runs")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["rule_name"] for i in items] == ["My ping", "Org webhook"]  # newest first; nobody else's personal
    assert items[0]["rule_is_personal"] is True and items[1]["rule_is_personal"] is False
    assert r.json()["total"] == 2 and r.headers["X-Total-Count"] == "2"

    assert [i["rule_id"] for i in (await client.get("/automations/runs", params={"status": "FAILED"})).json()["items"]] == [org.id]
    assert [i["rule_id"] for i in (await client.get("/automations/runs", params={"scope": "personal"})).json()["items"]] == [mine.id]
    assert [i["rule_id"] for i in (await client.get("/automations/runs", params={"q": "sqli"})).json()["items"]] == [org.id]
    assert [i["rule_id"] for i in (await client.get("/automations/runs", params={"rule_id": mine.id})).json()["items"]] == [mine.id]

    # Without automation_view: only their own personal rules; asking for org is refused.
    authenticate_as(plain)
    names = [i["rule_name"] for i in (await client.get("/automations/runs")).json()["items"]]
    assert names == ["Plain's own"]
    assert (await client.get("/automations/runs", params={"scope": "org"})).status_code == 403
