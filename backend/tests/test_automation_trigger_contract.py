"""The rule editor's trigger catalogue (models.automation.TRIGGER_TYPES) is a
contract with the code that logs activity: every trigger it offers must fire
when its action happens through the API, and every field it offers for
conditions must be in that trigger's context. A trigger nothing fires, or a
field that is never set, is a rule that silently never runs (several catalog
triggers were like that until 1.7/1.8).

evaluate_rules is replaced with a recorder, so this checks the names and
contexts handed to the engine, not rule matching (test_match_condition_*)."""

from __future__ import annotations
import pytest
from tests.factories import _make_engagement_role, _make_engagement
from models.permission import Permission


@pytest.fixture
def fired(monkeypatch):
    from utils import automation_engine
    seen: list[tuple[str, dict]] = []

    async def record(db, trigger_type, context):
        seen.append((trigger_type, dict(context)))

    async def record_one(db, rule, trigger_type, context):
        # The time-based scheduler evaluates rule by rule.
        seen.append((trigger_type, dict(context)))
    monkeypatch.setattr(automation_engine, "evaluate_rules", record)
    monkeypatch.setattr(automation_engine, "evaluate_rule", record_one)
    return seen


@pytest.fixture
def no_minio(monkeypatch):
    from utils.storage import storage_service

    async def fake_upload(content, name, content_type=None):
        return name
    monkeypatch.setattr(storage_service, "upload_file", fake_upload)


def _ok(r):
    assert r.status_code in (200, 201), (r.request.method, str(r.request.url), r.status_code, r.text)
    return r.json()


async def _drive_every_action(client, db_session, make_user):
    """One of each action the catalogue names, through the API."""
    eng = _ok(await client.post("/engagements", json={
        "name": "Trigger contract", "client_name": "c", "engagement_type": "Red Team",
        "start_date": "2027-01-01T00:00:00"}))
    eid = eng["id"]
    _ok(await client.put(f"/engagements/{eid}", json={"description": "edited"}))
    _ok(await client.put(f"/engagements/{eid}", json={"status": "IN_PROGRESS"}))

    role = await _make_engagement_role(db_session, ["engagement_view"])
    member = await make_user()
    await db_session.commit()
    _ok(await client.put(f"/engagements/{eid}", json={"assignments": [{"user_id": member.id, "role_id": role.id}]}))
    _ok(await client.put(f"/engagements/{eid}", json={"assignments": []}))

    fid = _ok(await client.post("/findings", json={
        "engagement_id": eid, "title": "f", "severity": "HIGH", "description": "d", "cvss_score": 7.5}))["id"]
    _ok(await client.put(f"/findings/{fid}", json={"title": "f2"}))
    _ok(await client.put(f"/findings/{fid}", json={"status": "IN_REVIEW"}))
    _ok(await client.post(f"/findings/{fid}/evidence", files={"file": ("a.txt", b"x", "text/plain")}))

    tid = _ok(await client.post("/testcases", json={
        "engagement_id": eid, "title": "tc", "category": "Recon", "description": "d"}))["id"]
    _ok(await client.put(f"/testcases/{tid}", json={"title": "tc2"}))
    _ok(await client.put(f"/testcases/{tid}", json={"is_executed": True}))

    aid = _ok(await client.post("/assets", json={
        "engagement_id": eid, "name": "dc01", "asset_type": "Server", "identifier": "10.1.2.3"}))["id"]
    _ok(await client.put(f"/assets/{aid}", json={"description": "edited"}))

    _ok(await client.post(f"/engagements/{eid}/notes", json={"title": "n", "content": "x"}))
    _ok(await client.post("/vault", json={
        "engagement_id": eid, "name": "v", "item_type": "Credential", "username": "u", "password": "p"}))

    cid = _ok(await client.post("/cleanup-artifacts", json={"engagement_id": eid, "title": "c", "artifact_type": "FILE"}))["id"]
    _ok(await client.put(f"/cleanup-artifacts/{cid}", json={"description": "edited"}))
    _ok(await client.put(f"/cleanup-artifacts/{cid}", json={"status": "CLEANED"}))

    thread = _ok(await client.post("/discussions/threads", json={
        "engagement_id": eid, "resource_type": "finding", "resource_id": fid, "title": "t"}))
    _ok(await client.post("/discussions/comments", json={"thread_id": thread["id"], "content": "hello"}))

    # Infrastructure: assign a domain, burn it, and run the expiry job over one due a notice.
    did = _ok(await client.post("/infra/domains", json={"name": "trigger-contract.example"}))["id"]
    _ok(await client.post("/infra/assignments", json={
        "domain_id": did, "engagement_id": eid, "started_on": "2027-01-01", "purpose": "PHISHING"}))
    _ok(await client.put(f"/infra/domains/{did}", json={"status": "BURNED"}))
    sid = _ok(await client.post("/infra/items", json={"name": "trigger-contract-server"}))["id"]
    _ok(await client.put(f"/infra/items/{sid}", json={"status": "BURNED"}))
    from datetime import datetime, timedelta
    from models.infra_domain import InfraDomain
    from models.infra_item import InfraItem
    from utils.infra_lifecycle import run_domain_expiry_check, run_server_expiry_check
    db_session.add(InfraDomain(name="expiring-contract.example",
                               expires_on=datetime.utcnow().date() + timedelta(days=3)))
    db_session.add(InfraItem(name="expiring-contract-server", infra_type="VPS",
                             expires_on=datetime.utcnow().date() + timedelta(days=3)))
    await db_session.commit()
    assert await run_domain_expiry_check(db_session)
    assert await run_server_expiry_check(db_session)

    # Time-based triggers: an org rule for each, an engagement each one is
    # due on, and one scheduler pass.
    from models.automation import AutomationRule, SCHEDULED_TRIGGERS
    from models.cleanup_artifact import CleanupArtifact
    from models.engagement import EngagementStatus
    from utils.automation_schedule import run_scheduled_triggers
    now = datetime.utcnow()
    await _make_engagement(db_session, start_date=now - timedelta(days=30), end_date=now + timedelta(days=2))
    await _make_engagement(db_session, status=EngagementStatus.PLANNING,
                           start_date=now - timedelta(days=60), end_date=now - timedelta(days=3))
    reporting = await _make_engagement(db_session, status=EngagementStatus.REPORTING)
    db_session.add(CleanupArtifact(engagement_id=reporting.id, title="implant", artifact_type="FILE"))
    for trigger in SCHEDULED_TRIGGERS:
        db_session.add(AutomationRule(name=trigger, trigger_type=trigger, conditions=[], actions=[],
                                      trigger_config={"days": 7} if trigger == "engagement_ending" else None))
    await db_session.commit()
    assert len(await run_scheduled_triggers(db_session)) >= len(SCHEDULED_TRIGGERS)


async def test_every_catalog_trigger_fires_with_its_fields(client, db_session, make_user, authenticate_as, fired, no_minio):
    from models.automation import TRIGGER_TYPES

    authenticate_as(await make_user(role="admin"))
    await _drive_every_action(client, db_session, make_user)

    by_trigger: dict[str, list[dict]] = {}
    for name, ctx in fired:
        by_trigger.setdefault(name, []).append(ctx)

    missing = sorted(t for t in TRIGGER_TYPES if t != "manual" and t not in by_trigger)
    assert not missing, f"catalog triggers that never fired: {missing}"

    # A field is available where _match_condition looks: a top-level key,
    # or the post-update value in context["changes"].
    def has(ctx, field):
        return field in ctx or isinstance((ctx.get("changes") or {}).get(field), dict)

    lacking = {}
    for trigger, spec in TRIGGER_TYPES.items():
        for field in spec["fields"]:
            if trigger in by_trigger and not any(has(ctx, field) for ctx in by_trigger[trigger]):
                lacking.setdefault(trigger, []).append(field)
    assert not lacking, f"condition fields offered but never in the context: {lacking}"

    # And the status triggers match on the status they moved to.
    from utils.automation_engine import _match_condition
    for trigger, new in (("finding_status_changed", "IN_REVIEW"), ("engagement_status_changed", "IN_PROGRESS"),
                         ("cleanup_status_changed", "CLEANED")):
        ctx = by_trigger[trigger][-1]
        assert _match_condition({"field": "status", "operator": "equals", "value": new}, ctx), (trigger, ctx)
    ctx = by_trigger["created_finding"][-1]
    assert _match_condition({"field": "cvss_score", "operator": "gte", "value": "7"}, ctx)
    assert _match_condition({"field": "severity", "operator": "equals", "value": "high"}, ctx)


async def test_status_triggers_fire_only_on_a_transition(client, db_session, make_user, authenticate_as, fired):
    """Creating a finding, or editing it without touching status, must not
    fire finding_status_changed (it did once, matching "when Verified"
    rules on brand-new findings)."""
    from tests.factories import _make_engagement

    authenticate_as(await make_user(role="admin"))
    eng = await _make_engagement(db_session)
    await db_session.commit()
    fid = _ok(await client.post("/findings", json={"engagement_id": eng.id, "title": "f", "severity": "LOW", "description": "d"}))["id"]
    _ok(await client.put(f"/findings/{fid}", json={"title": "renamed"}))
    _ok(await client.put(f"/findings/{fid}", json={"status": "OPEN"}))  # unchanged
    assert "finding_status_changed" not in [t for t, _ in fired]
    _ok(await client.put(f"/findings/{fid}", json={"status": "IN_REVIEW"}))
    changed = [c for t, c in fired if t == "finding_status_changed"]
    assert len(changed) == 1 and changed[0]["changes"]["status"] == {"old": "OPEN", "new": "IN_REVIEW"}


@pytest.fixture
def rule_triggers(monkeypatch):
    """Triggers passed to the automation engine (automations run inline in tests)."""
    seen: list[str] = []

    async def _capture(db, trigger, context):
        seen.append(trigger)

    import utils.automation_engine as ae
    monkeypatch.setattr(ae, "evaluate_rules", _capture)
    return seen


async def test_comment_and_execution_triggers_fire(db_session, rule_triggers):
    from utils.collaboration import create_activity_log
    eng = await _make_engagement(db_session)
    await create_activity_log(db_session, engagement_id=eng.id, user_id=None, action="created_comment",
                              resource_type="comment", resource_id="c1", resource_name="x")
    await create_activity_log(db_session, engagement_id=eng.id, user_id=None, action="updated_testcase",
                              resource_type="testcase", resource_id="t1", resource_name="x",
                              extra_context={"changes": {"is_executed": {"old": False, "new": True}}})
    # Un-executing is not an execution.
    await create_activity_log(db_session, engagement_id=eng.id, user_id=None, action="updated_testcase",
                              resource_type="testcase", resource_id="t1", resource_name="x",
                              extra_context={"changes": {"is_executed": {"old": True, "new": False}}})
    assert rule_triggers.count("created_comment") == 1
    assert rule_triggers.count("executed_testcase") == 1


async def test_team_changes_fire_assigned_and_removed_user(client, db_session, make_user, authenticate_as, rule_triggers):
    eng = await _make_engagement(db_session)
    member = await make_user(role="operator")
    role = await _make_engagement_role(db_session, [Permission.ENGAGEMENT_VIEW.value])
    authenticate_as(await make_user(role="admin"))

    r = await client.put(f"/engagements/{eng.id}", json={"assignments": [{"user_id": member.id, "role_id": role.id}]})
    assert r.status_code == 200, r.text
    assert rule_triggers.count("assigned_user") == 1 and "removed_user" not in rule_triggers

    # Resaving the same team is not a change.
    r = await client.put(f"/engagements/{eng.id}", json={"assignments": [{"user_id": member.id, "role_id": role.id}]})
    assert r.status_code == 200, r.text
    assert rule_triggers.count("assigned_user") == 1

    r = await client.put(f"/engagements/{eng.id}", json={"assignments": []})
    assert r.status_code == 200, r.text
    assert rule_triggers.count("removed_user") == 1


def test_every_catalog_trigger_has_an_emitter():
    """A rule-editor trigger nothing emits is a rule that silently never runs."""
    import re
    from pathlib import Path
    from models.automation import TRIGGER_TYPES  # noqa: F401  (name checked below)
    src = "\n".join(p.read_text() for p in Path(".").glob("routers/*.py")) + Path("utils/collaboration.py").read_text()
    src += Path("utils/infra_lifecycle.py").read_text()  # the daily domain expiry job
    src += Path("utils/automation_schedule.py").read_text()  # the time-based trigger scheduler
    for trigger in TRIGGER_TYPES:
        if trigger == "manual" or trigger.endswith("_status_changed"):
            continue  # run-now button; status triggers are derived in collaboration.py
        assert re.search(rf'["\']{trigger}["\']', src), f"no code path emits trigger {trigger!r}"
