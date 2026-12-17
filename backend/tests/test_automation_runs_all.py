"""GET /automations/runs: every visible rule's runs in one list. Org rules
need automation_view; personal rules show to their owner only."""

from __future__ import annotations

from datetime import datetime, timedelta

from models.automation import AutomationRule, AutomationRun
from models.permission import Permission
from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role


async def _rule_with_run(db, name, status, owner=None, at=None, resource="Finding X", engagement_id=None,
                        resource_type="finding"):
    rule = AutomationRule(name=name, trigger_type="created_finding", conditions=[], actions=[],
                          owner_user_id=owner)
    db.add(rule)
    await db.flush()
    db.add(AutomationRun(rule_id=rule.id, trigger_type="created_finding", resource_type=resource_type,
                         resource_name=resource, resource_id="rec-1", engagement_id=engagement_id, started_at=at or datetime.utcnow(),
                         finished_at=at or datetime.utcnow(), status=status, action_results=[]))
    await db.flush()
    return rule


async def test_all_runs_visibility_and_filters(client, db_session, make_user, authenticate_as):
    viewer = await make_user(role="operator")
    await _grant(db_session, viewer, Permission.AUTOMATION_VIEW.value)
    plain = await make_user(role="operator")
    other = await make_user(role="operator")
    eng = await _make_engagement(db_session)
    await _assign(db_session, viewer, eng, await _make_engagement_role(db_session, ["engagement_view", "finding_view"]))
    now = datetime.utcnow()
    org = await _rule_with_run(db_session, "Org webhook", "FAILED", at=now - timedelta(minutes=5), resource="SQLi",
                               engagement_id=eng.id)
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


async def test_run_log_hides_records_the_reader_cannot_view(client, db_session, make_user, authenticate_as):
    """S1: a rule the reader can open still fires on engagements they can't.
    Those runs list with the record's name and id withheld, and search never
    matches the hidden name (the dry run's rule: the type's *_view there)."""
    reader = await make_user(role="operator")
    await _grant(db_session, reader, Permission.AUTOMATION_VIEW.value, Permission.INFRA_VIEW.value)
    mine, theirs = await _make_engagement(db_session), await _make_engagement(db_session)
    await _assign(db_session, reader, mine, await _make_engagement_role(db_session, ["engagement_view", "finding_view"]))
    # On ``mine`` the reader holds finding_view but not vault_view.
    now = datetime.utcnow()
    seen = await _rule_with_run(db_session, "Seen", "SUCCESS", at=now, resource="Visible SQLi", engagement_id=mine.id)
    hidden = await _rule_with_run(db_session, "Hidden", "SUCCESS", at=now - timedelta(minutes=1),
                                  resource="Secret Corp RCE", engagement_id=theirs.id)
    vault = await _rule_with_run(db_session, "Vault", "SUCCESS", at=now - timedelta(minutes=2),
                                 resource="domain admin creds", engagement_id=mine.id, resource_type="vault_item")
    infra = await _rule_with_run(db_session, "Infra", "SUCCESS", at=now - timedelta(minutes=3),
                                 resource="c2.example.org", resource_type="infra_domain")
    orphan = await _rule_with_run(db_session, "Orphan", "SUCCESS", at=now - timedelta(minutes=4),
                                  resource="no engagement", resource_type="finding")
    await db_session.commit()

    authenticate_as(reader)
    items = {i["rule_id"]: i for i in (await client.get("/automations/runs")).json()["items"]}
    assert items[seen.id]["resource_name"] == "Visible SQLi" and items[seen.id]["resource_id"] == "rec-1"
    assert items[infra.id]["resource_name"] == "c2.example.org"
    for rule in (hidden, vault, orphan):
        assert items[rule.id]["resource_name"] is None and items[rule.id]["resource_id"] is None, rule.name
    assert items[hidden.id]["rule_name"] == "Hidden"  # the rule itself stays visible

    async def search(q):
        return [i["rule_id"] for i in (await client.get("/automations/runs", params={"q": q})).json()["items"]]
    assert await search("secret corp") == []
    assert await search("domain admin") == []
    assert await search("visible") == [seen.id]
    assert await search("hidden") == [hidden.id]  # the rule name still matches
    r = await client.get(f"/automations/{hidden.id}/runs")
    assert r.status_code == 200 and r.json()["items"][0]["resource_name"] is None

    # An admin reads every engagement: nothing withheld.
    authenticate_as(await make_user(role="admin"))
    items = {i["rule_id"]: i for i in (await client.get("/automations/runs")).json()["items"]}
    assert items[hidden.id]["resource_name"] == "Secret Corp RCE"
    assert items[vault.id]["resource_name"] == "domain admin creds"
