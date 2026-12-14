"""Infrastructure lifecycle: domains (CRUD, validation), server type / status
validation, engagement assignments (burned / same-client confirm, the
engagement-permission check, the engagement infrastructure read), the daily
expiry job and the opt-in DNS check."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from tests.factories import _assign, _grant, _make_engagement, _make_engagement_role

TODAY = datetime.utcnow().date()


def _ok(r, code=(200, 201)):
    assert r.status_code in (code if isinstance(code, tuple) else (code,)), (r.status_code, r.text)
    return r.json() if r.content else None


async def _infra_types(db, *names):
    from models.configurable_type import ConfigurableType
    db.add_all([ConfigurableType(id=str(uuid.uuid4()), category="infra", name=n, sort_order=i)
                for i, n in enumerate(names)])
    await db.flush()


async def _logs(db, resource_type, action=None):
    from models.discussion import ActivityLog
    q = select(ActivityLog).where(ActivityLog.resource_type == resource_type)
    if action:
        q = q.where(ActivityLog.action == action)
    return (await db.execute(q)).scalars().all()


def _domain_name():
    return f"d{uuid.uuid4().hex[:8]}.example.com"


# ── Domains ──────────────────────────────────────────────────────

async def test_domain_crud_and_validation(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    server = _ok(await client.post("/infra/items", json={"name": "redir", "ip_address": "203.0.113.7"}))

    base = _domain_name()
    created = _ok(await client.post("/infra/domains", json={
        "name": f"  {base.upper()}. ", "registrar": "Namecheap", "expires_on": (TODAY + timedelta(days=90)).isoformat(),
        "status": "in_use", "server_ids": [server["id"]],
    }), 201)
    assert created["name"] == base and created["status"] == "IN_USE"
    assert [s["id"] for s in created["servers"]] == [server["id"]]

    # Schema validation: 422.
    for bad in ({"name": "not a domain"}, {"name": "localhost"}, {"name": "-bad.example.com"},
                {"name": _domain_name(), "status": "LOST"}):
        assert (await client.post("/infra/domains", json=bad)).status_code == 422, bad
    # Unknown server id: 400. Duplicate (any case): 409.
    assert (await client.post("/infra/domains", json={"name": _domain_name(), "server_ids": ["nope"]})).status_code == 400
    assert (await client.post("/infra/domains", json={"name": base.upper()})).status_code == 409

    # Burning stamps burned_on; changing expiry re-arms the notices.
    from models.infra_domain import InfraDomain
    row = await db_session.get(InfraDomain, created["id"])
    row.last_expiry_notice_days = 14
    await db_session.commit()
    upd = _ok(await client.put(f"/infra/domains/{created['id']}", json={
        "status": "BURNED", "burned_reason": "Flagged by Proofpoint",
        "expires_on": (TODAY + timedelta(days=400)).isoformat(), "server_ids": []}))
    assert upd["status"] == "BURNED" and upd["burned_on"] == TODAY.isoformat() and upd["servers"] == []
    assert upd["last_expiry_notice_days"] is None
    assert (await client.put(f"/infra/domains/{created['id']}", json={"status": None})).status_code == 422

    listed = _ok(await client.get("/infra/domains", params={"status": "BURNED"}))
    assert created["id"] in {d["id"] for d in listed["items"]}
    assert created["id"] not in {d["id"] for d in _ok(await client.get("/infra/domains", params={"status": "AVAILABLE"}))["items"]}
    soon = _ok(await client.post("/infra/domains", json={"name": _domain_name(),
                                                          "expires_on": (TODAY + timedelta(days=10)).isoformat()}), 201)
    expiring = {d["id"] for d in _ok(await client.get("/infra/domains", params={"expiring_within": 30}))["items"]}
    assert soon["id"] in expiring and created["id"] not in expiring

    _ok(await client.delete(f"/infra/domains/{created['id']}"), 204)
    assert (await client.get(f"/infra/domains/{created['id']}")).status_code == 404

    actions = {log.action for log in await _logs(db_session, "infra_domain")}
    assert {"created_infra_domain", "updated_infra_domain", "deleted_infra_domain"} <= actions


async def test_domain_writes_need_infra_permissions(client, db_session, make_user, authenticate_as):
    viewer = await make_user()
    await _grant(db_session, viewer, "infra_view")
    authenticate_as(viewer)
    assert (await client.get("/infra/domains")).status_code == 200
    assert (await client.post("/infra/domains", json={"name": _domain_name()})).status_code == 403
    authenticate_as(await make_user())
    assert (await client.get("/infra/domains")).status_code == 403


async def test_domain_burned_fires_trigger(client, db_session, make_user, authenticate_as, monkeypatch):
    from utils import automation_engine
    fired = []

    async def record(db, trigger, context):
        fired.append((trigger, dict(context)))
    monkeypatch.setattr(automation_engine, "evaluate_rules", record)
    authenticate_as(await make_user(role="admin"))
    d = _ok(await client.post("/infra/domains", json={"name": _domain_name()}), 201)
    _ok(await client.put(f"/infra/domains/{d['id']}", json={"registrar": "Porkbun"}))
    assert "domain_burned" not in [t for t, _ in fired]
    _ok(await client.put(f"/infra/domains/{d['id']}", json={"status": "BURNED"}))
    [ctx] = [c for t, c in fired if t == "domain_burned"]
    assert ctx["status"] == "BURNED" and ctx["resource_name"] == d["name"]


# ── Servers: type / status validation + audit ────────────────────

async def test_server_type_and_status_validation(client, db_session, make_user, authenticate_as):
    await _infra_types(db_session, "VPS", "C2", "REDIRECTOR", "OTHER")
    authenticate_as(await make_user(role="admin"))

    item = _ok(await client.post("/infra/items", json={"name": "c2-a", "infra_type": "c2", "status": "standby"}), 201)
    assert (item["infra_type"], item["status"]) == ("C2", "STANDBY")
    r = await client.post("/infra/items", json={"name": "x", "infra_type": "BOGUS"})
    assert r.status_code == 400 and "BOGUS" in r.json()["detail"]
    assert (await client.post("/infra/items", json={"name": "x", "status": "running"})).status_code == 422

    assert (await client.put(f"/infra/items/{item['id']}", json={"infra_type": "nope"})).status_code == 400
    assert (await client.put(f"/infra/items/{item['id']}", json={"status": "gone"})).status_code == 422
    upd = _ok(await client.put(f"/infra/items/{item['id']}", json={"infra_type": "redirector", "status": "ACTIVE"}))
    assert (upd["infra_type"], upd["status"]) == ("REDIRECTOR", "ACTIVE")
    _ok(await client.delete(f"/infra/items/{item['id']}"), 204)

    actions = [log.action for log in await _logs(db_session, "infra_item")]
    assert {"created_infra_item", "updated_infra_item", "deleted_infra_item"} <= set(actions)
    [upd_log] = await _logs(db_session, "infra_item", "updated_infra_item")
    assert upd_log.engagement_id is None and "infra_type" in upd_log.details


# ── Assignments ──────────────────────────────────────────────────

@pytest.fixture
async def world(db_session, make_user):
    from models.client import Client
    from models.infra_domain import InfraDomain
    from models.infra_item import InfraItem
    acme = Client(id=str(uuid.uuid4()), name=f"Acme {uuid.uuid4().hex[:6]}")
    other = Client(id=str(uuid.uuid4()), name=f"Other {uuid.uuid4().hex[:6]}")
    db_session.add_all([acme, other])
    await db_session.flush()
    w = {
        "eng1": await _make_engagement(db_session, client_id=acme.id),
        "eng2": await _make_engagement(db_session, client_id=acme.id),
        "eng_other": await _make_engagement(db_session, client_id=other.id),
        "server": InfraItem(id=str(uuid.uuid4()), name="c2-main", infra_type="C2", ip_address="198.51.100.9"),
        "domain": InfraDomain(id=str(uuid.uuid4()), name=_domain_name()),
        "burned": InfraDomain(id=str(uuid.uuid4()), name=_domain_name(), status="BURNED",
                              burned_on=TODAY - timedelta(days=5), burned_reason="Blocklisted"),
        "admin": await make_user(role="admin"),
    }
    db_session.add_all([w["server"], w["domain"], w["burned"]])
    await db_session.commit()
    return w


def _assign_body(w, eng, **kw):
    body = {"engagement_id": w[eng].id, "started_on": (TODAY - timedelta(days=3)).isoformat(), **kw}
    return body


async def test_assignment_create_end_and_warnings(client, db_session, authenticate_as, world):
    w = world
    authenticate_as(w["admin"])
    srv = _ok(await client.post("/infra/assignments", json=_assign_body(w, "eng1", infra_item_id=w["server"].id,
                                                                         purpose="c2")), 201)
    assert srv["kind"] == "server" and srv["target_name"] == "c2-main" and srv["is_active"]

    # Burned domain: 409 with a machine-readable code until confirmed.
    r = await client.post("/infra/assignments", json=_assign_body(w, "eng1", domain_id=w["burned"].id))
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert detail["code"] == "confirm_required" and [x["code"] for x in detail["warnings"]] == ["domain_burned"]
    _ok(await client.post("/infra/assignments", json=_assign_body(w, "eng1", domain_id=w["burned"].id, confirm=True)), 201)

    # A clean domain assigns at once; reusing it against the same client warns, another client doesn't.
    first = _ok(await client.post("/infra/assignments", json=_assign_body(w, "eng1", domain_id=w["domain"].id,
                                                                           purpose="Phishing")), 201)
    assert first["purpose"] == "Phishing"
    r = await client.post("/infra/assignments", json=_assign_body(w, "eng2", domain_id=w["domain"].id))
    assert r.status_code == 409 and r.json()["detail"]["warnings"][0]["code"] == "domain_used_for_client"
    _ok(await client.post("/infra/assignments", json=_assign_body(w, "eng2", domain_id=w["domain"].id, confirm=True)), 201)
    _ok(await client.post("/infra/assignments", json=_assign_body(w, "eng_other", domain_id=w["domain"].id)), 201)

    # Exactly one target; end date not before start.
    assert (await client.post("/infra/assignments", json=_assign_body(
        w, "eng1", infra_item_id=w["server"].id, domain_id=w["domain"].id))).status_code == 422
    assert (await client.post("/infra/assignments", json=_assign_body(w, "eng1"))).status_code == 422
    assert (await client.post(f"/infra/assignments/{srv['id']}/end",
                              json={"ended_on": (TODAY - timedelta(days=10)).isoformat()})).status_code == 400

    ended = _ok(await client.post(f"/infra/assignments/{srv['id']}/end",
                                  json={"ended_on": (TODAY - timedelta(days=1)).isoformat()}))
    assert ended["ended_on"] == (TODAY - timedelta(days=1)).isoformat() and not ended["is_active"]
    assert [a["id"] for a in _ok(await client.get(f"/infra/items/{w['server'].id}/assignments"))] == [srv["id"]]
    assert len(_ok(await client.get(f"/infra/domains/{w['domain'].id}/assignments"))) == 3
    assert _ok(await client.get("/infra/assignments", params={"infra_item_id": w["server"].id, "active": True})) == []

    _ok(await client.delete(f"/infra/assignments/{first['id']}"), 204)
    assert len(_ok(await client.get(f"/infra/domains/{w['domain'].id}/assignments"))) == 2

    logs = await _logs(db_session, "infra_assignment")
    assert {"infra_assigned", "ended_infra_assignment", "deleted_infra_assignment"} <= {x.action for x in logs}
    # The engagement log names the kind, not the server / domain.
    assert all(x.engagement_id and w["server"].name not in (x.resource_name or "") for x in logs)


async def test_assignment_needs_engagement_view(client, db_session, make_user, authenticate_as, world):
    w = world
    editor = await make_user()
    await _grant(db_session, editor, "infra_view", "infra_edit")
    await db_session.commit()
    authenticate_as(editor)
    body = _assign_body(w, "eng1", infra_item_id=w["server"].id)
    assert (await client.post("/infra/assignments", json=body)).status_code == 404

    # An assignment on an engagement they can't see: hidden from history, not writable.
    authenticate_as(w["admin"])
    hidden = _ok(await client.post("/infra/assignments", json=body), 201)
    authenticate_as(editor)
    assert _ok(await client.get(f"/infra/items/{w['server'].id}/assignments")) == []
    assert (await client.post(f"/infra/assignments/{hidden['id']}/end")).status_code == 404
    assert (await client.delete(f"/infra/assignments/{hidden['id']}")).status_code == 404

    await _assign(db_session, editor, w["eng1"], await _make_engagement_role(db_session, ["engagement_view"]))
    await db_session.commit()
    _ok(await client.post("/infra/assignments", json=body), 201)
    assert len(_ok(await client.get(f"/infra/items/{w['server'].id}/assignments"))) == 2

    # infra_view alone can't write.
    reader = await make_user()
    await _grant(db_session, reader, "infra_view")
    await _assign(db_session, reader, w["eng1"], await _make_engagement_role(db_session, ["engagement_view"]))
    await db_session.commit()
    authenticate_as(reader)
    assert (await client.post("/infra/assignments", json=body)).status_code == 403


async def test_engagement_infrastructure_read(client, db_session, make_user, authenticate_as, world):
    w = world
    authenticate_as(w["admin"])
    _ok(await client.post("/infra/assignments", json=_assign_body(w, "eng1", infra_item_id=w["server"].id)), 201)
    _ok(await client.post("/infra/assignments", json=_assign_body(w, "eng1", domain_id=w["domain"].id)), 201)
    url = f"/infra/engagements/{w['eng1'].id}"
    got = _ok(await client.get(url))
    assert [s["target_name"] for s in got["servers"]] == ["c2-main"]
    assert [d["domain_id"] for d in got["domains"]] == [w["domain"].id]
    assert got["servers"][0]["client_name"].startswith("Acme")

    member = await make_user()
    await _assign(db_session, member, w["eng1"], await _make_engagement_role(db_session, ["engagement_view"]))
    outsider = await make_user()
    await _grant(db_session, outsider, "infra_view")
    await db_session.commit()
    authenticate_as(member)  # engagement_view without infra_view
    assert (await client.get(url)).status_code == 403
    authenticate_as(outsider)  # infra_view without the engagement
    assert (await client.get(url)).status_code == 403
    await _grant(db_session, member, "infra_view")
    await db_session.commit()
    authenticate_as(member)
    assert len(_ok(await client.get(url))["servers"]) == 1


# ── Expiry job ───────────────────────────────────────────────────

async def test_expiry_job_thresholds_and_no_double_notify(db_session, make_user, monkeypatch):
    from models.infra_domain import InfraDomain
    from models.notification import Notification
    from utils import automation_engine
    from utils.infra_lifecycle import run_domain_expiry_check

    fired = []

    async def record(db, trigger, context):
        fired.append((trigger, dict(context)))
    monkeypatch.setattr(automation_engine, "evaluate_rules", record)

    today = date(2027, 3, 1)
    editor = await make_user()
    await _grant(db_session, editor, "infra_edit")
    bystander = await make_user()
    await _grant(db_session, bystander, "infra_view")

    def dom(days, **kw):
        return InfraDomain(id=str(uuid.uuid4()), name=_domain_name(), expires_on=today + timedelta(days=days), **kw)
    d30, d14, d3, d10, d45 = dom(30), dom(14), dom(3), dom(10), dom(45)
    lapsed, lapsed_auto, retired = dom(-1), dom(-2, auto_renew=True), dom(5, status="RETIRED")
    db_session.add_all([d30, d14, d3, d10, d45, lapsed, lapsed_auto, retired])
    await db_session.commit()

    sent = {n["domain_id"]: n["threshold"] for n in await run_domain_expiry_check(db_session, today=today)}
    assert sent == {d30.id: 30, d14.id: 14, d3.id: 3, d10.id: 14, lapsed.id: 0, lapsed_auto.id: 0}
    assert lapsed.status == "EXPIRED" and lapsed_auto.status == "AVAILABLE"

    async def count(user):
        return (await db_session.execute(select(func.count()).select_from(Notification).where(
            Notification.user_id == user.id, Notification.event_type == "domain_expiring"))).scalar_one()
    assert await count(editor) == 6 and await count(bystander) == 0
    assert sum(1 for t, _ in fired if t == "domain_expiring") == 6

    # Same day again: nothing new.
    assert await run_domain_expiry_check(db_session, today=today) == []
    # Days later: only newly crossed thresholds, once each.
    later = today + timedelta(days=16)  # d30 -> 14 left, d14 -> expired, d45 -> 29 left
    again = {n["domain_id"]: n["threshold"] for n in await run_domain_expiry_check(db_session, today=later)}
    assert again == {d30.id: 14, d14.id: 0, d3.id: 0, d10.id: 0, d45.id: 30}
    assert await run_domain_expiry_check(db_session, today=later) == []
    assert await count(editor) == 11


# ── DNS check ────────────────────────────────────────────────────

async def test_dns_check_disabled_then_enabled(client, db_session, make_user, authenticate_as, monkeypatch):
    import dns.resolver
    from utils import infra_lifecycle

    admin = await make_user(role="admin")
    authenticate_as(admin)
    server = _ok(await client.post("/infra/items", json={"name": "redir", "ip_address": "203.0.113.5"}), 201)
    d = _ok(await client.post("/infra/domains", json={"name": _domain_name(), "server_ids": [server["id"]]}), 201)

    assert _ok(await client.get("/infra/settings")) == {"dns_check_enabled": False, "currency": "USD"}
    r = await client.post(f"/infra/domains/{d['id']}/dns-check")
    assert r.status_code == 403 and "turned off" in r.json()["detail"]

    # Only manage_site_settings may turn it on.
    editor = await make_user()
    await _grant(db_session, editor, "infra_view", "infra_edit")
    await db_session.commit()
    authenticate_as(editor)
    assert (await client.put("/infra/settings", json={"dns_check_enabled": True})).status_code == 403
    authenticate_as(admin)
    assert _ok(await client.put("/infra/settings", json={"dns_check_enabled": True}))["dns_check_enabled"] is True

    answers = {"A": ["203.0.113.5"], "AAAA": [], "CNAME": dns.resolver.NoAnswer()}

    async def fake_resolve(name, rdtype):
        assert name == d["name"]
        a = answers[rdtype]
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(infra_lifecycle, "_resolve", fake_resolve)

    authenticate_as(editor)
    got = _ok(await client.post(f"/infra/domains/{d['id']}/dns-check"))
    assert got["records"] == {"A": ["203.0.113.5"], "AAAA": [], "CNAME": []}
    assert got["matches_linked_servers"] is True and got["unmatched_addresses"] == []
    assert "CNAME" in got["errors"] and got["checked_at"]

    answers["A"] = ["203.0.113.5", "192.0.2.44"]
    got = _ok(await client.post(f"/infra/domains/{d['id']}/dns-check"))
    assert got["matches_linked_servers"] is False and got["unmatched_addresses"] == ["192.0.2.44"]
    stored = _ok(await client.get(f"/infra/domains/{d['id']}"))
    assert stored["last_dns_check_at"] and stored["last_dns_check_result"]["unmatched_addresses"] == ["192.0.2.44"]

    # A viewer can't run it.
    viewer = await make_user()
    await _grant(db_session, viewer, "infra_view")
    await db_session.commit()
    authenticate_as(viewer)
    assert (await client.post(f"/infra/domains/{d['id']}/dns-check")).status_code == 403
