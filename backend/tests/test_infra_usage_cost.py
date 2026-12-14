"""Infrastructure: server lifecycle (expiry, burned, the daily job), cost on
servers and domains with the summary strip's spend math, who-is-using-what
(usage on list / detail rows, idle days, restricted engagement names), the
server detail's pointing domains, bulk domain add and bulk status / burn /
end-assignment."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role

TODAY = datetime.utcnow().date()


def _ok(r, code=(200, 201)):
    assert r.status_code in (code if isinstance(code, tuple) else (code,)), (r.status_code, r.text)
    return r.json() if r.content else None


def _dname():
    return f"d{uuid.uuid4().hex[:8]}.example.com"


def _day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


async def _logs(db, resource_type, action=None):
    from models.discussion import ActivityLog
    q = select(ActivityLog).where(ActivityLog.resource_type == resource_type)
    if action:
        q = q.where(ActivityLog.action == action)
    return (await db.execute(q)).scalars().all()


@pytest.fixture
def fired(monkeypatch):
    from utils import automation_engine
    seen = []

    async def record(db, trigger, context):
        seen.append((trigger, dict(context)))
    monkeypatch.setattr(automation_engine, "evaluate_rules", record)
    return seen


# ── Server lifecycle ─────────────────────────────────────────────

async def test_server_expiry_burn_and_cost_fields(client, db_session, make_user, authenticate_as, fired):
    authenticate_as(await make_user(role="admin"))
    s = _ok(await client.post("/infra/items", json={
        "name": "c2-life", "expires_on": _day(40), "auto_renew": True,
        "cost_amount": "120.00", "cost_period": "yearly"}), 201)
    assert s["expires_on"] == _day(40) and s["auto_renew"] is True and s["status"] == "ACTIVE"
    assert (s["cost_amount"], s["cost_period"], s["monthly_cost"]) == (120.0, "YEARLY", 10.0)

    from models.infra_item import InfraItem
    row = await db_session.get(InfraItem, s["id"])
    row.last_expiry_notice_days = 30
    await db_session.commit()

    # Burning stamps burned_on; a new expiry date re-arms the notices.
    upd = _ok(await client.put(f"/infra/items/{s['id']}", json={
        "status": "burned", "burned_reason": "Flagged by EDR", "expires_on": _day(400)}))
    assert upd["status"] == "BURNED" and upd["burned_on"] == TODAY.isoformat()
    assert upd["burned_reason"] == "Flagged by EDR" and upd["last_expiry_notice_days"] is None
    [ctx] = [c for t, c in fired if t == "server_burned"]
    assert ctx["resource_name"] == "c2-life" and ctx["status"] == "BURNED"
    assert ctx["changes"]["expires_on"]["new"] == _day(400)  # JSON-safe for webhook actions
    assert len(await _logs(db_session, "infra_item", "updated_infra_item")) == 1

    # An amount alone is monthly; clearing it clears the period; one-time has no run rate.
    m = _ok(await client.put(f"/infra/items/{s['id']}", json={"cost_amount": None}))
    assert m["cost_amount"] is None and m["cost_period"] is None and m["monthly_cost"] is None
    m = _ok(await client.post("/infra/items", json={"name": "m", "cost_amount": 5}), 201)
    assert (m["cost_period"], m["monthly_cost"]) == ("MONTHLY", 5.0)
    one = _ok(await client.post("/infra/items", json={"name": "o", "cost_amount": 99, "cost_period": "one-time"}), 201)
    assert (one["cost_period"], one["monthly_cost"]) == ("ONE_TIME", None)

    for bad in ({"cost_amount": -1}, {"cost_amount": "1.234"}, {"cost_amount": 1, "cost_period": "weekly"},
                {"auto_renew": None}, {"status": "lost"}):
        assert (await client.put(f"/infra/items/{s['id']}", json=bad)).status_code == 422, bad

    # Filters and sorts: expiring_within, monthly_cost.
    soon = _ok(await client.post("/infra/items", json={"name": "soon", "expires_on": _day(5)}), 201)
    ids = {i["id"] for i in _ok(await client.get("/infra/items", params={"expiring_within": 30}))["items"]}
    assert soon["id"] in ids and s["id"] not in ids
    by_cost = _ok(await client.get("/infra/items", params={"sort_by": "monthly_cost", "sort_order": "desc"}))
    assert by_cost["items"][0]["id"] == m["id"]


async def test_server_expiry_job(db_session, make_user, fired):
    from models.infra_item import InfraItem
    from models.notification import Notification
    from utils.infra_lifecycle import run_infra_expiry_check, run_server_expiry_check

    today = date(2027, 3, 1)
    editor = await make_user()
    await _grant(db_session, editor, "infra_edit")
    viewer = await make_user()
    await _grant(db_session, viewer, "infra_view")

    def srv(days, **kw):
        return InfraItem(id=str(uuid.uuid4()), name=f"s-{uuid.uuid4().hex[:6]}", infra_type="VPS",
                         expires_on=today + timedelta(days=days), **kw)
    s30, s3, s10, s60 = srv(30), srv(3), srv(10), srv(60)
    lapsed, lapsed_auto, gone = srv(-1), srv(-4, auto_renew=True), srv(2, status="DECOMMISSIONED")
    db_session.add_all([s30, s3, s10, s60, lapsed, lapsed_auto, gone])
    await db_session.commit()

    sent = {n["server_id"]: n["threshold"] for n in await run_server_expiry_check(db_session, today=today)}
    assert sent == {s30.id: 30, s3.id: 3, s10.id: 14, lapsed.id: 0, lapsed_auto.id: 0}
    assert lapsed.status == "EXPIRED" and lapsed_auto.status == "ACTIVE" and gone.status == "DECOMMISSIONED"

    async def count(user):
        return (await db_session.execute(select(func.count()).select_from(Notification).where(
            Notification.user_id == user.id, Notification.event_type == "server_expiring"))).scalar_one()
    assert await count(editor) == 5 and await count(viewer) == 0
    assert sum(1 for t, _ in fired if t == "server_expiring") == 5
    assert {log.resource_id for log in await _logs(db_session, "infra_item", "server_expiring")} == set(sent)

    # The daily job runs both kinds; nothing repeats the same day.
    assert await run_infra_expiry_check(db_session, today=today) == []
    later = {n["server_id"]: n["threshold"]
             for n in await run_infra_expiry_check(db_session, today=today + timedelta(days=17))}
    assert later == {s30.id: 14, s3.id: 0, s10.id: 0}


# ── Usage, idle days, restricted names ───────────────────────────

@pytest.fixture
async def world(db_session, make_user):
    from models.client import Client
    from models.infra_domain import InfraAssignment, InfraDomain, InfraDomainServer
    from models.infra_item import InfraItem
    acme = Client(id=str(uuid.uuid4()), name=f"Acme {uuid.uuid4().hex[:6]}")
    db_session.add(acme)
    await db_session.flush()
    open_eng = await _make_engagement(db_session, client_id=acme.id, name="Open op")
    secret_eng = await _make_engagement(db_session, name="Secret op")
    created = datetime.utcnow() - timedelta(days=50)
    w = {
        "open": open_eng, "secret": secret_eng,
        "busy": InfraItem(id=str(uuid.uuid4()), name="busy", infra_type="C2", created_at=created),
        "hidden": InfraItem(id=str(uuid.uuid4()), name="hidden", infra_type="C2", created_at=created),
        "rested": InfraItem(id=str(uuid.uuid4()), name="rested", infra_type="VPS", created_at=created),
        "fresh": InfraItem(id=str(uuid.uuid4()), name="fresh", infra_type="VPS", created_at=created),
        "dead": InfraItem(id=str(uuid.uuid4()), name="dead", infra_type="VPS", status="DECOMMISSIONED",
                          created_at=created),
        "dom": InfraDomain(id=str(uuid.uuid4()), name=_dname()),
    }
    db_session.add_all([w[k] for k in ("busy", "hidden", "rested", "fresh", "dead", "dom")])
    await db_session.flush()
    db_session.add_all([
        InfraAssignment(infra_item_id=w["busy"].id, engagement_id=open_eng.id, purpose="C2",
                        started_on=TODAY - timedelta(days=3)),
        InfraAssignment(infra_item_id=w["hidden"].id, engagement_id=secret_eng.id,
                        started_on=TODAY - timedelta(days=3)),
        InfraAssignment(infra_item_id=w["rested"].id, engagement_id=secret_eng.id,
                        started_on=TODAY - timedelta(days=30), ended_on=TODAY - timedelta(days=12)),
        InfraAssignment(domain_id=w["dom"].id, engagement_id=secret_eng.id, started_on=TODAY),
        InfraDomainServer(domain_id=w["dom"].id, infra_item_id=w["busy"].id),
    ])
    await db_session.commit()
    viewer = await make_user()
    await _grant(db_session, viewer, "infra_view", "infra_edit")
    await _assign(db_session, viewer, open_eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await db_session.commit()
    w["viewer"] = viewer
    return w


async def test_usage_idle_days_and_restricted_names(client, authenticate_as, world):
    w = world
    authenticate_as(w["viewer"])
    rows = {i["name"]: i for i in _ok(await client.get("/infra/items", params={"limit": 200}))["items"]}

    busy = rows["busy"]["usage"]
    assert busy["in_use"] and busy["restricted_count"] == 0 and busy["idle_days"] is None
    [eng] = busy["engagements"]
    assert eng["engagement_name"] == "Open op" and eng["client_name"].startswith("Acme") and eng["purpose"] == "C2"

    # In use on an engagement the viewer can't see: counted, never named.
    hidden = rows["hidden"]["usage"]
    assert hidden["in_use"] and hidden["engagements"] == [] and hidden["restricted_count"] == 1
    body = str(_ok(await client.get("/infra/items", params={"limit": 200})))
    assert "Secret op" not in body and w["secret"].id not in body

    # Idle: since the day after the last assignment ended, else since creation.
    assert rows["rested"]["usage"]["idle_days"] == 11
    assert rows["rested"]["usage"]["idle_since"] == (TODAY - timedelta(days=11)).isoformat()
    assert rows["fresh"]["usage"]["idle_days"] == 50

    # Usage filters: idle leaves out decommissioned servers.
    in_use = {i["name"] for i in _ok(await client.get("/infra/items", params={"usage": "in_use"}))["items"]}
    idle = {i["name"] for i in _ok(await client.get("/infra/items", params={"usage": "idle"}))["items"]}
    assert {"busy", "hidden"} <= in_use and not in_use & {"rested", "fresh", "dead"}
    assert {"rested", "fresh"} <= idle and not idle & {"busy", "hidden", "dead"}

    # Detail: usage and the domains pointing at the server.
    detail = _ok(await client.get(f"/infra/items/{w['busy'].id}"))
    assert detail["usage"]["engagements"][0]["engagement_name"] == "Open op"
    assert [d["name"] for d in detail["domains"]] == [w["dom"].name]

    dom = _ok(await client.get(f"/infra/domains/{w['dom'].id}"))
    assert dom["usage"]["in_use"] and dom["usage"]["restricted_count"] == 1 and dom["usage"]["engagements"] == []
    assert "Secret op" not in str(_ok(await client.get("/infra/domains")))
    assert "Secret op" not in str(_ok(await client.get("/infra/summary")))


async def test_summary_counts_and_spend(client, db_session, make_user, authenticate_as):
    from models.infra_domain import InfraAssignment, InfraDomain
    from models.infra_item import InfraItem
    eng = await _make_engagement(db_session)
    items = {
        "used": InfraItem(name="used", infra_type="C2", cost_amount=Decimal("20"), cost_period="MONTHLY"),
        "idle": InfraItem(name="idle", infra_type="VPS", cost_amount=Decimal("120"), cost_period="YEARLY"),
        "once": InfraItem(name="once", infra_type="VPS", cost_amount=Decimal("500"), cost_period="ONE_TIME"),
        "burned": InfraItem(name="burned", infra_type="VPS", status="BURNED", cost_amount=Decimal("7.50"),
                            cost_period="MONTHLY", expires_on=TODAY + timedelta(days=10)),
        "dead": InfraItem(name="dead", infra_type="VPS", status="DECOMMISSIONED", cost_amount=Decimal("99"),
                          cost_period="MONTHLY", expires_on=TODAY + timedelta(days=10)),
    }
    domains = {
        "d1": InfraDomain(name=_dname(), cost_amount=Decimal("12"), cost_period="YEARLY",
                          expires_on=TODAY + timedelta(days=20)),
        "d2": InfraDomain(name=_dname(), status="RETIRED", cost_amount=Decimal("30"), cost_period="YEARLY",
                          expires_on=TODAY + timedelta(days=20)),
        "d3": InfraDomain(name=_dname(), status="BURNED", expires_on=TODAY + timedelta(days=90)),
    }
    db_session.add_all([*items.values(), *domains.values()])
    await db_session.flush()
    db_session.add_all([
        InfraAssignment(infra_item_id=items["used"].id, engagement_id=eng.id, started_on=TODAY),
        InfraAssignment(domain_id=domains["d1"].id, engagement_id=eng.id, started_on=TODAY - timedelta(days=9),
                        ended_on=TODAY + timedelta(days=1)),
    ])
    await db_session.commit()
    viewer = await make_user()
    await _grant(db_session, viewer, "infra_view")
    await db_session.commit()
    authenticate_as(viewer)

    got = _ok(await client.get("/infra/summary"))
    assert got["currency"] == "USD"
    assert got["servers"] == {"total": 5, "in_use": 1, "idle": 3, "burned": 1, "expiring_30": 1}
    assert got["domains"] == {"total": 3, "in_use": 1, "idle": 1, "burned": 1, "expiring_30": 1}
    # Live run rate: used 20 + idle 120/12 + burned 7.50 + d1 12/12 (one-time, decommissioned, retired left out).
    assert got["monthly_spend"] == 38.5
    # Idle part: idle 10 + burned 7.50 (d1 and "used" are in use).
    assert got["idle_monthly_spend"] == 17.5

    authenticate_as(await make_user())
    assert (await client.get("/infra/summary")).status_code == 403


async def test_currency_setting(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    authenticate_as(admin)
    assert _ok(await client.put("/infra/settings", json={"currency": "eur"})) == {
        "dns_check_enabled": False, "currency": "EUR"}
    assert _ok(await client.get("/infra/summary"))["currency"] == "EUR"
    assert (await client.put("/infra/settings", json={"currency": "EURO"})).status_code == 422
    assert (await client.put("/infra/settings", json={"currency": "1$a"})).status_code == 422
    editor = await make_user()
    await _grant(db_session, editor, "infra_view", "infra_edit")
    await db_session.commit()
    authenticate_as(editor)
    assert (await client.put("/infra/settings", json={"currency": "GBP"})).status_code == 403


# ── Bulk ─────────────────────────────────────────────────────────

async def test_bulk_domain_add(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    existing = _ok(await client.post("/infra/domains", json={"name": _dname()}), 201)["name"]
    a, b = _dname(), _dname()
    text = f"{a.upper()}\n{b}, {existing}  # already there\n{a}\nnot_a_domain\n\n# comment line\n"
    got = _ok(await client.post("/infra/domains/bulk-add", json={
        "text": text, "registrar": "Porkbun", "cost_amount": 12, "cost_period": "YEARLY",
        "expires_on": _day(365)}), 201)
    assert sorted(d["name"] for d in got["created"]) == sorted([a, b])
    assert all(d["registrar"] == "Porkbun" and d["monthly_cost"] == 1.0 for d in got["created"])
    assert got["existing"] == [existing] and got["duplicates"] == [a]
    assert [x["value"] for x in got["invalid"]] == ["not_a_domain"]
    assert len(await _logs(db_session, "infra_domain", "created_infra_domain")) == 3

    too_many = "\n".join(f"x{i}.example.com" for i in range(201))
    assert (await client.post("/infra/domains/bulk-add", json={"text": too_many})).status_code == 400
    assert (await client.post("/infra/domains/bulk-add", json={"text": "  \n# only a comment"})).status_code == 400

    viewer = await make_user()
    await _grant(db_session, viewer, "infra_view", "infra_edit")
    await db_session.commit()
    authenticate_as(viewer)
    assert (await client.post("/infra/domains/bulk-add", json={"text": _dname()})).status_code == 403


async def test_bulk_status_burn_and_end(client, db_session, make_user, authenticate_as, world, fired):
    w = world
    admin = await make_user(role="admin")
    authenticate_as(admin)
    ids = [w["busy"].id, w["fresh"].id]

    # Every id must exist; nothing changes otherwise.
    r = await client.post("/infra/bulk", json={"kind": "server", "action": "burn", "ids": ids + ["nope"]})
    assert r.status_code == 400 and "nope" in r.json()["detail"]
    assert w["busy"].status == "ACTIVE"
    # A domain status isn't a server status; the batch is capped.
    assert (await client.post("/infra/bulk", json={"kind": "server", "action": "set_status",
                                                   "status": "RETIRED", "ids": ids})).status_code == 422
    assert (await client.post("/infra/bulk", json={"kind": "server", "action": "set_status",
                                                   "ids": ids})).status_code == 422
    assert (await client.post("/infra/bulk", json={"kind": "server", "action": "burn",
                                                   "ids": [str(i) for i in range(201)]})).status_code == 422

    got = _ok(await client.post("/infra/bulk", json={"kind": "server", "action": "set_status",
                                                     "status": "standby", "ids": ids}))
    assert (got["updated"], got["unchanged"]) == (2, 0)
    got = _ok(await client.post("/infra/bulk", json={"kind": "server", "action": "set_status",
                                                     "status": "STANDBY", "ids": ids}))
    assert (got["updated"], got["unchanged"]) == (0, 2)

    got = _ok(await client.post("/infra/bulk", json={"kind": "server", "action": "burn", "ids": ids,
                                                     "burned_reason": "Caught"}))
    assert got["updated"] == 2
    detail = _ok(await client.get(f"/infra/items/{w['fresh'].id}"))
    assert (detail["status"], detail["burned_on"], detail["burned_reason"]) == ("BURNED", TODAY.isoformat(), "Caught")
    assert sum(1 for t, _ in fired if t == "server_burned") == 2
    logs = await _logs(db_session, "infra_item", "updated_infra_item")
    assert len(logs) == 4 and all(log.details.endswith("(bulk)") for log in logs)

    got = _ok(await client.post("/infra/bulk", json={"kind": "domain", "action": "burn", "ids": [w["dom"].id]}))
    assert got["updated"] == 1 and any(t == "domain_burned" for t, _ in fired)

    # End assignments as the viewer: the one on an engagement they can't see
    # is skipped (and not named), the visible one ends.
    authenticate_as(w["viewer"])
    got = _ok(await client.post("/infra/bulk", json={
        "kind": "server", "action": "end_assignments", "ids": [w["busy"].id, w["hidden"].id, w["fresh"].id]}))
    assert (got["updated"], got["unchanged"], got["ended_assignments"]) == (1, 1, 1)
    assert [s["id"] for s in got["skipped"]] == [w["hidden"].id]
    assert "Secret op" not in str(got)
    rows = {i["name"]: i for i in _ok(await client.get("/infra/items", params={"limit": 200}))["items"]}
    # Ended today: still current today (as the history's is_active), with its end date.
    assert rows["busy"]["usage"]["engagements"][0]["ended_on"] == TODAY.isoformat()
    assert rows["hidden"]["usage"]["restricted_count"] == 1
    [end_log] = await _logs(db_session, "infra_assignment", "ended_infra_assignment")
    assert end_log.engagement_id == w["open"].id

    # infra_view alone can't run any bulk action.
    reader = await make_user()
    await _grant(db_session, reader, "infra_view")
    await db_session.commit()
    authenticate_as(reader)
    for action in ("burn", "end_assignments"):
        assert (await client.post("/infra/bulk", json={"kind": "server", "action": action,
                                                       "ids": ids})).status_code == 403
