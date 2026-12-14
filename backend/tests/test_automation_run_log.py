"""Automation run history (automation_runs) and the dry run.

Every firing writes one run row with per-action results; webhook secrets
(URL path, headers, body) never reach it; each rule keeps its newest
RUN_HISTORY_PER_RULE rows; a failed log write doesn't undo the actions.
The dry run (POST /automations/{id}/test) resolves what each action would
do and sends / records nothing. Runs are read under automation_view; the
dry run and its event list need automation_edit."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from sqlalchemy import func, select, text

from models.automation import AutomationRule, AutomationRun
from models.permission import Permission
from tests.factories import _grant, _make_engagement, _make_finding

SECRET_URL = "https://hooks.example.com/services/T000/B000/s3cr3tT0ken"


@pytest.fixture(autouse=True)
def _no_dns(monkeypatch):
    import schemas.automation as sa_mod
    from utils import automation_engine

    async def ok(_url):
        return None
    monkeypatch.setattr(sa_mod, "validate_outbound_url_sync", lambda _u: None)
    monkeypatch.setattr(automation_engine, "validate_outbound_url", ok)


class _FakeClient:
    """Stands in for httpx.AsyncClient: answers ``status`` or raises ``exc``."""
    calls: list = []

    def __init__(self, status=200, exc=None):
        self.status, self.exc = status, exc

    def __call__(self, *a, **kw):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def request(self, method, url, headers=None, content=None):
        _FakeClient.calls.append((method, url))
        if self.exc:
            raise self.exc
        return httpx.Response(self.status)

    async def get(self, url, headers=None):
        return await self.request("GET", url, headers)


def _http(monkeypatch, **kw):
    from utils import automation_engine
    _FakeClient.calls = []
    monkeypatch.setattr(automation_engine.httpx, "AsyncClient", _FakeClient(**kw))


async def _rule(db, actions, **kw) -> AutomationRule:
    fields = dict(name="r", trigger_type="created_finding", conditions=[], actions=actions)
    fields.update(kw)
    rule = AutomationRule(**fields)
    db.add(rule)
    await db.flush()
    return rule


async def _runs(db, rule_id):
    return (await db.execute(select(AutomationRun).where(AutomationRun.rule_id == rule_id)
                             .order_by(AutomationRun.started_at.desc()))).scalars().all()


def _hook(**extra):
    return {"type": "webhook", "url": SECRET_URL, "method": "POST",
            "headers": {"X-Api-Key": "k3y-v4lue"}, "body_template": '{"text": "body-s3cret {{resource_name}}"}',
            **extra}


async def _fire(db, eng, rule, name="SQLi"):
    from utils.automation_engine import evaluate_rules
    await evaluate_rules(db, rule.trigger_type, {
        "action": rule.trigger_type, "resource_type": "finding", "resource_id": str(uuid.uuid4()),
        "resource_name": name, "engagement_id": eng.id, "user_id": None, "details": "d", "severity": "HIGH"})
    await db.flush()


# ── run log ───────────────────────────────────────────────────────────

async def test_success_run_logged_with_per_action_results(db_session, make_user, monkeypatch):
    _http(monkeypatch, status=204)
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    rule = await _rule(db_session, [{"type": "notify_users", "user_ids": [admin.id]}, _hook()])
    await _fire(db_session, eng, rule)

    [run] = await _runs(db_session, rule.id)
    assert run.status == "SUCCESS" and run.trigger_type == "created_finding"
    assert run.engagement_id == eng.id and run.resource_type == "finding" and run.resource_name == "SQLi"
    assert run.started_at and run.finished_at and run.finished_at >= run.started_at
    assert [(r["index"], r["type"], r["status"]) for r in run.action_results] == [
        (0, "notify_users", "SUCCESS"), (1, "webhook", "SUCCESS")]
    assert run.action_results[0]["detail"] == "notified 1 recipient"
    assert run.action_results[1]["detail"] == "HTTP 204"


async def test_refused_webhook_is_failed_and_partial(db_session, make_user, monkeypatch):
    # The connection error names the full URL, as some transports do.
    _http(monkeypatch, exc=httpx.ConnectError(f"[Errno 111] Connection refused: {SECRET_URL}"))
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    rule = await _rule(db_session, [{"type": "notify_users", "user_ids": [admin.id]}, _hook()])
    await _fire(db_session, eng, rule)

    [run] = await _runs(db_session, rule.id)
    assert run.status == "PARTIAL"
    hook = run.action_results[1]
    assert hook["status"] == "FAILED" and hook["detail"].startswith("ConnectError")
    assert "Connection refused" in hook["detail"]

    # Only the webhook: FAILED overall. An HTTP error status fails it too.
    only = await _rule(db_session, [_hook()])
    await _fire(db_session, eng, only)
    assert (await _runs(db_session, only.id))[0].status == "FAILED"
    _http(monkeypatch, status=500)
    await _fire(db_session, eng, only)
    latest = (await _runs(db_session, only.id))[0]
    assert latest.status == "FAILED" and latest.action_results[0]["detail"] == "HTTP 500"


async def test_run_log_stores_no_secrets(db_session, make_user, monkeypatch):
    _http(monkeypatch, exc=httpx.ConnectError(f"refused {SECRET_URL} /services/T000/B000/s3cr3tT0ken"))
    eng = await _make_engagement(db_session)
    rule = await _rule(db_session, [_hook()])
    await _fire(db_session, eng, rule)
    raw = (await db_session.execute(text(
        "SELECT action_results::text, coalesce(resource_name, '') FROM automation_runs WHERE rule_id = :r"),
        {"r": rule.id})).one()
    stored = " ".join(raw)
    for secret in ("s3cr3tT0ken", "/services/T000", "k3y-v4lue", "X-Api-Key", "body-s3cret"):
        assert secret not in stored, secret


async def test_skipped_run_and_manual_run_endpoint(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    rule = await _rule(db_session, [{"type": "webhook"}], trigger_type="manual")  # no URL
    await db_session.commit()
    authenticate_as(admin)
    assert (await client.post(f"/automations/{rule.id}/run")).status_code == 200
    [run] = await _runs(db_session, rule.id)
    assert run.status == "SKIPPED" and run.trigger_type == "manual"
    assert run.action_results == [{"index": 0, "type": "webhook", "status": "SKIPPED", "detail": "no URL configured"}]


async def test_retention_keeps_newest_runs(db_session, monkeypatch):
    import models.automation as am
    from utils.automation_engine import execute_rule_actions
    monkeypatch.setattr(am, "RUN_HISTORY_PER_RULE", 3)
    rule = await _rule(db_session, [], trigger_type="manual")
    other = await _rule(db_session, [], trigger_type="manual")
    await execute_rule_actions(db_session, other, {"action": "manual"})
    for i in range(5):
        await execute_rule_actions(db_session, rule, {"action": "manual", "resource_name": f"run{i}"})
    runs = await _runs(db_session, rule.id)
    assert [r.resource_name for r in runs] == ["run4", "run3", "run2"]
    assert len(await _runs(db_session, other.id)) == 1  # pruning is per rule


async def test_log_failure_never_breaks_the_actions(db_session, make_user, monkeypatch):
    import models.automation as am
    from models.notification import Notification
    from utils.automation_engine import execute_rule_actions

    class Boom:
        rule_id = AutomationRun.rule_id

        def __init__(self, **kw):
            raise RuntimeError("log table gone")
    monkeypatch.setattr(am, "AutomationRun", Boom)
    admin = await make_user(role="admin")
    rule = await _rule(db_session, [{"type": "notify_users", "user_ids": [admin.id]}], trigger_type="manual")
    summary = await execute_rule_actions(db_session, rule, {"action": "manual"})
    assert summary["status"] == "SUCCESS"
    await db_session.flush()
    assert (await db_session.execute(select(func.count()).select_from(Notification)
                                     .where(Notification.user_id == admin.id))).scalar_one() == 1


async def test_runs_endpoint_and_last_run_on_the_list(client, db_session, make_user, authenticate_as, monkeypatch):
    _http(monkeypatch, status=503)
    eng = await _make_engagement(db_session)
    rule = await _rule(db_session, [_hook()])
    await _fire(db_session, eng, rule)
    await db_session.commit()

    viewer = await make_user(role="operator")
    await _grant(db_session, viewer, Permission.AUTOMATION_VIEW.value)
    nobody = await make_user(role="operator")
    await db_session.commit()

    authenticate_as(nobody)
    assert (await client.get(f"/automations/{rule.id}/runs")).status_code == 403

    authenticate_as(viewer)
    r = await client.get(f"/automations/{rule.id}/runs")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 1 and body["items"][0]["status"] == "FAILED"
    assert body["items"][0]["action_results"][0]["detail"] == "HTTP 503"
    assert "s3cr3t" not in r.text
    listed = {x["id"]: x for x in (await client.get("/automations")).json()["items"]}
    assert listed[rule.id]["last_run_status"] == "FAILED" and listed[rule.id]["last_run_at"]
    assert (await client.get(f"/automations/{rule.id}")).json()["last_run_status"] == "FAILED"


# ── dry run ───────────────────────────────────────────────────────────

@pytest.fixture
def nothing_sent(monkeypatch):
    """Any real send / write path fails the test."""
    import utils.collaboration as collab
    import utils.email_service as mail
    from utils import automation_engine

    def boom(*a, **k):
        raise AssertionError("dry run tried to send")

    async def aboom(*a, **k):
        raise AssertionError("dry run tried to send")
    monkeypatch.setattr(collab, "create_notification", aboom)
    monkeypatch.setattr(mail, "send_email", aboom)
    monkeypatch.setattr(automation_engine.httpx, "AsyncClient", boom)


async def _finding_event(db, eng, actor):
    """A finding and its created_finding activity row (written directly, so
    no rule fires while setting up)."""
    from models.discussion import ActivityLog
    from models.finding import Tag
    finding = await _make_finding(db, eng, title="Kerberoastable svc")
    tag = Tag(name=f"auto-{uuid.uuid4().hex[:6]}")
    log = ActivityLog(engagement_id=eng.id, user_id=actor.id, action="created_finding",
                      resource_type="finding", resource_id=finding.id, resource_name=finding.title,
                      details="Created finding")
    db.add_all([tag, log])
    await db.commit()
    return finding, tag, log


async def test_dry_run_resolves_parameters_and_sends_nothing(client, db_session, make_user, authenticate_as,
                                                            nothing_sent):
    admin = await make_user(role="admin")
    recipient = await make_user(role="admin", full_name="Rita Recipient")
    eng = await _make_engagement(db_session)
    finding, tag, log = await _finding_event(db_session, eng, admin)
    rule = await _rule(db_session, [
        {"type": "notify_users", "user_ids": [recipient.id], "message": "New finding"},
        _hook(),
        {"type": "email", "recipients": ["soc@example.com"], "subject": "Alert: {{resource_name}}",
         "body_template": "Found {{resource_name}} ({{severity}})"},
        {"type": "add_tags", "tag_ids": [tag.id]},
    ], conditions=[{"field": "severity", "operator": "equals", "value": "high"}], trigger_count=4)
    await db_session.commit()
    authenticate_as(admin)

    events = (await client.get(f"/automations/{rule.id}/test-events")).json()["items"]
    assert [e["id"] for e in events] == [log.id] and events[0]["source"] == "activity"

    r = await client.post(f"/automations/{rule.id}/test", json={"event_id": log.id})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["dry_run"] is True and out["recorded"] is False and out["would_fire"] is True
    assert out["event"]["id"] == log.id
    assert out["conditions"] == [{"field": "severity", "operator": "equals", "value": "high",
                                  "actual": "HIGH", "matched": True}]
    notify, hook, mail, tags = out["actions"]
    assert notify["status"] == "WOULD_RUN"
    assert [u["id"] for u in notify["params"]["recipients"]] == [recipient.id]
    assert notify["params"]["message"] == "New finding"
    assert hook["params"]["url"] == "https://hooks.example.com/••••"
    assert hook["params"]["header_names"] == ["X-Api-Key"] and "k3y-v4lue" not in r.text
    assert "s3cr3tT0ken" not in r.text
    assert hook["params"]["body"] == '{"text": "body-s3cret Kerberoastable svc"}'
    assert mail["params"]["recipients"] == ["soc@example.com"]
    assert mail["params"]["subject"] == "Alert: Kerberoastable svc"
    assert mail["params"]["body"] == "Found Kerberoastable svc (HIGH)"
    assert tags["params"]["tags_to_add"] == [tag.name] and tags["status"] == "WOULD_RUN"

    # Nothing written: no run row, no trigger count, no tag on the finding.
    assert await _runs(db_session, rule.id) == []
    await db_session.refresh(rule)
    assert rule.trigger_count == 4
    from models.finding import Finding
    from sqlalchemy.orm import selectinload
    f = (await db_session.execute(select(Finding).where(Finding.id == finding.id)
                                  .options(selectinload(Finding.tags)).execution_options(populate_existing=True))
         ).scalar_one()
    assert f.tags == []

    # Without an event the newest candidate is used; a non-matching condition is reported.
    rule2 = await _rule(db_session, [_hook()], conditions=[{"field": "severity", "operator": "equals",
                                                            "value": "low"}])
    await db_session.commit()
    out = (await client.post(f"/automations/{rule2.id}/test")).json()
    assert out["event"]["id"] == log.id and out["would_fire"] is False
    assert out["conditions"][0]["matched"] is False


async def test_dry_run_permission_gating(client, db_session, make_user, authenticate_as, nothing_sent):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    _finding, _tag, log = await _finding_event(db_session, eng, admin)
    rule = await _rule(db_session, [{"type": "notify_users", "user_ids": [admin.id]}])
    viewer = await make_user(role="operator")
    await _grant(db_session, viewer, Permission.AUTOMATION_VIEW.value)
    editor = await make_user(role="operator")  # automation_edit, but not on the engagement
    await _grant(db_session, editor, Permission.AUTOMATION_VIEW.value, Permission.AUTOMATION_EDIT.value)
    await db_session.commit()

    authenticate_as(viewer)
    assert (await client.get(f"/automations/{rule.id}/runs")).status_code == 200
    assert (await client.post(f"/automations/{rule.id}/test", json={})).status_code == 403
    assert (await client.get(f"/automations/{rule.id}/test-events")).status_code == 403

    # automation_edit runs the dry run, but only on events it can view.
    authenticate_as(editor)
    assert (await client.get(f"/automations/{rule.id}/test-events")).json()["items"] == []
    assert (await client.post(f"/automations/{rule.id}/test", json={"event_id": log.id})).status_code == 404
    r = await client.post(f"/automations/{rule.id}/test", json={})
    assert r.status_code == 200 and r.json()["event"] is None

    # Someone else's personal rule is invisible.
    personal = await _rule(db_session, [], owner_user_id=admin.id)
    await db_session.commit()
    assert (await client.post(f"/automations/{personal.id}/test", json={})).status_code == 404
    assert (await client.get(f"/automations/{personal.id}/runs")).status_code == 404


def test_run_status_rollup():
    from utils.automation_engine import run_status
    s, f, k = {"status": "SUCCESS"}, {"status": "FAILED"}, {"status": "SKIPPED"}
    assert run_status([]) == "SKIPPED"
    assert run_status([k, k]) == "SKIPPED"
    assert run_status([s, k]) == "SUCCESS"
    assert run_status([s, f]) == "PARTIAL"
    assert run_status([f, k]) == "FAILED"


def test_error_detail_scrubs_the_url():
    from utils.automation_engine import _error_detail
    d = _error_detail(RuntimeError(f"boom at {SECRET_URL} and /services/T000/B000/s3cr3tT0ken"), SECRET_URL)
    assert "s3cr3tT0ken" not in d and "hooks.example.com" in d
    assert json.dumps(d)
