"""Time-based automation triggers (utils.automation_schedule).

Each (rule, engagement, occurrence) fires once; a moved date re-arms it; an
occurrence that stops qualifying is forgotten (so it can fire again later);
the pass is idempotent and runs under a cluster claim. Fires go through the
normal engine path, so the run log records them."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from models.automation import AutomationRule, AutomationRun, AutomationScheduleFire
from models.cleanup_artifact import CleanupArtifact, CleanupArtifactStatus
from models.engagement import EngagementStatus
from models.engagement_phase import EngagementPhase
from tests.factories import _make_engagement
from utils.automation_schedule import run_once, run_scheduled_triggers

TODAY = date(2027, 3, 10)


def _at(days: int) -> datetime:
    return datetime.combine(TODAY, datetime.min.time()) + timedelta(days=days, hours=17)


async def _rule(db, trigger, **kw) -> AutomationRule:
    fields = dict(name=trigger, trigger_type=trigger, conditions=[], actions=[])
    fields.update(kw)
    rule = AutomationRule(**fields)
    db.add(rule)
    await db.commit()
    return rule


async def _fires(db, rule_id):
    return (await db.execute(select(AutomationScheduleFire).where(AutomationScheduleFire.rule_id == rule_id)
                             .execution_options(populate_existing=True))).scalars().all()


def _for(fired, rule):
    return [f for f in fired if f["rule_id"] == rule.id]


async def test_engagement_ending_fires_once_and_rearms(db_session, make_user):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, end_date=_at(3))
    far = await _make_engagement(db_session, end_date=_at(20))
    done = await _make_engagement(db_session, end_date=_at(1), status=EngagementStatus.COMPLETED)
    rule = await _rule(db_session, "engagement_ending", trigger_config={"days": 7},
                       actions=[{"type": "notify_users", "user_ids": [admin.id]}])
    tight = await _rule(db_session, "engagement_ending", trigger_config={"days": 2})

    fired = await run_scheduled_triggers(db_session, TODAY)
    assert [(f["engagement_id"], f["anchor"]) for f in _for(fired, rule)] == [(eng.id, _at(3).date().isoformat())]
    assert not _for(fired, tight)  # 3 days out, rule says 2
    assert far.id not in {f["engagement_id"] for f in fired} and done.id not in {f["engagement_id"] for f in fired}

    # Through the engine: a run row with the event's context.
    [run] = (await db_session.execute(select(AutomationRun).where(AutomationRun.rule_id == rule.id))).scalars().all()
    assert run.trigger_type == "engagement_ending" and run.engagement_id == eng.id and run.status == "SUCCESS"

    # Same day again: nothing new (idempotent).
    assert _for(await run_scheduled_triggers(db_session, TODAY), rule) == []
    assert _for(await run_scheduled_triggers(db_session, TODAY + timedelta(days=1)), rule) == []

    # The end date moves (still within the window): re-armed, fires again.
    eng.end_date = _at(5)
    await db_session.commit()
    again = _for(await run_scheduled_triggers(db_session, TODAY), rule)
    assert [f["anchor"] for f in again] == [_at(5).date().isoformat()]
    assert len(await _fires(db_session, rule.id)) == 1

    # Moved out of the window: forgotten; back in: fires again.
    eng.end_date = _at(30)
    await db_session.commit()
    assert _for(await run_scheduled_triggers(db_session, TODAY), rule) == []
    assert await _fires(db_session, rule.id) == []
    eng.end_date = _at(5)
    await db_session.commit()
    assert len(_for(await run_scheduled_triggers(db_session, TODAY), rule)) == 1


async def test_conditions_gate_and_unmatched_is_not_recorded(db_session):
    eng = await _make_engagement(db_session, end_date=_at(4))
    rule = await _rule(db_session, "engagement_ending", trigger_config={"days": 7},
                       conditions=[{"field": "days_left", "operator": "lte", "value": "2"}])
    assert _for(await run_scheduled_triggers(db_session, TODAY), rule) == []
    assert await _fires(db_session, rule.id) == []
    fired = _for(await run_scheduled_triggers(db_session, TODAY + timedelta(days=2)), rule)
    assert [f["engagement_id"] for f in fired] == [eng.id]


async def test_scoped_rule_and_disabled_rule(db_session):
    a = await _make_engagement(db_session, end_date=_at(1))
    await _make_engagement(db_session, end_date=_at(1))
    scoped = await _rule(db_session, "engagement_ending", engagement_id=a.id)
    off = await _rule(db_session, "engagement_ending", is_enabled=False)
    fired = await run_scheduled_triggers(db_session, TODAY)
    assert [f["engagement_id"] for f in _for(fired, scoped)] == [a.id]
    assert _for(fired, off) == []


async def _phases(db, eng, ends: dict):
    for name, order in EngagementPhase.DEFAULT_PHASES:
        db.add(EngagementPhase(engagement_id=eng.id, phase_name=name, sort_order=order,
                               planned_end=_at(ends[name]) if name in ends else None))
    await db.flush()


async def test_phase_overdue_uses_phase_dates(db_session):
    eng = await _make_engagement(db_session, status=EngagementStatus.IN_PROGRESS, end_date=_at(10))
    # PLANNING is past its date but the engagement moved beyond it; IN_PROGRESS is late.
    await _phases(db_session, eng, {"SCOPING": -20, "PLANNING": -10, "IN_PROGRESS": -2, "REPORTING": 10})
    on_hold = await _make_engagement(db_session, status=EngagementStatus.ON_HOLD, end_date=_at(-5))
    no_phases = await _make_engagement(db_session, status=EngagementStatus.REPORTING, end_date=_at(-4))
    done = await _make_engagement(db_session, status=EngagementStatus.COMPLETED, end_date=_at(-4))
    rule = await _rule(db_session, "phase_overdue")

    fired = _for(await run_scheduled_triggers(db_session, TODAY), rule)
    by_eng = {f["engagement_id"]: f for f in fired}
    assert set(by_eng) == {eng.id, no_phases.id}
    assert on_hold.id not in by_eng and done.id not in by_eng
    runs = {r.engagement_id: r for r in (await db_session.execute(
        select(AutomationRun).where(AutomationRun.rule_id == rule.id))).scalars().all()}
    assert set(runs) == {eng.id, no_phases.id}

    phase = (await db_session.execute(select(EngagementPhase).where(
        EngagementPhase.engagement_id == eng.id, EngagementPhase.phase_name == "IN_PROGRESS"))).scalar_one()
    assert by_eng[eng.id]["occurrence"] == phase.id
    assert by_eng[no_phases.id]["occurrence"] == "engagement"

    # The phase context carries the phase and how late it is.
    from utils.automation_schedule import due_occurrences
    [occ] = [o for o in await due_occurrences(db_session, rule, TODAY) if o["engagement_id"] == eng.id]
    assert occ["context"]["phase"] == "IN_PROGRESS" and occ["context"]["days_overdue"] == 2

    assert _for(await run_scheduled_triggers(db_session, TODAY), rule) == []  # once

    # The phase date moves (still past): fires again.
    phase.planned_end = _at(-1)
    await db_session.commit()
    assert [f["occurrence"] for f in _for(await run_scheduled_triggers(db_session, TODAY), rule)] == [phase.id]

    # The engagement moves on to REPORTING: no longer overdue, forgotten.
    eng.status = EngagementStatus.REPORTING
    await db_session.commit()
    assert _for(await run_scheduled_triggers(db_session, TODAY), rule) == []
    assert {f.engagement_id for f in await _fires(db_session, rule.id)} == {no_phases.id}


async def test_cleanup_pending_at_reporting(db_session):
    rep = await _make_engagement(db_session, status=EngagementStatus.REPORTING)
    active = await _make_engagement(db_session, status=EngagementStatus.IN_PROGRESS)
    clean = await _make_engagement(db_session, status=EngagementStatus.REPORTING)
    item = CleanupArtifact(engagement_id=rep.id, title="beacon", artifact_type="FILE")
    db_session.add_all([
        item,
        CleanupArtifact(engagement_id=rep.id, title="user", artifact_type="ACCOUNT",
                        status=CleanupArtifactStatus.PARTIALLY_CLEANED),
        CleanupArtifact(engagement_id=active.id, title="x", artifact_type="FILE"),
        CleanupArtifact(engagement_id=clean.id, title="y", artifact_type="FILE", status=CleanupArtifactStatus.CLEANED),
    ])
    rule = await _rule(db_session, "cleanup_pending_at_reporting",
                       conditions=[{"field": "pending_cleanup", "operator": "gte", "value": "1"}])

    fired = _for(await run_scheduled_triggers(db_session, TODAY), rule)
    assert [f["engagement_id"] for f in fired] == [rep.id]
    assert _for(await run_scheduled_triggers(db_session, TODAY), rule) == []

    # All cleaned: forgotten. A new outstanding item later: fires again.
    for c in (await db_session.execute(select(CleanupArtifact).where(CleanupArtifact.engagement_id == rep.id))).scalars():
        c.status = CleanupArtifactStatus.CLEANED
    await db_session.commit()
    assert _for(await run_scheduled_triggers(db_session, TODAY), rule) == []
    assert await _fires(db_session, rule.id) == []
    db_session.add(CleanupArtifact(engagement_id=rep.id, title="late", artifact_type="FILE"))
    await db_session.commit()
    assert [f["engagement_id"] for f in _for(await run_scheduled_triggers(db_session, TODAY), rule)] == [rep.id]


async def test_scheduled_triggers_never_fire_from_activity(db_session):
    from utils.automation_engine import evaluate_rules
    rule = await _rule(db_session, "engagement_ending")
    await evaluate_rules(db_session, "engagement_ending", {"action": "engagement_ending", "engagement_id": None})
    await db_session.flush()
    assert (await db_session.execute(select(AutomationRun).where(AutomationRun.rule_id == rule.id))).first() is None


async def test_claim_lets_one_worker_run(db_session, monkeypatch):
    """Two workers in the same interval: the second loses the claim."""
    from utils import cluster

    class FakeRedis:
        def __init__(self):
            self.keys = set()

        async def set(self, key, value, nx=False, ex=None):
            if nx and key in self.keys:
                return None
            self.keys.add(key)
            return True

    fake = FakeRedis()

    async def fake_redis():
        return fake
    monkeypatch.setattr(cluster, "async_redis", fake_redis)

    class Factory:
        def __call__(self):
            return self

        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc):
            return False

    await _make_engagement(db_session, end_date=datetime.utcnow() + timedelta(days=1))
    await _rule(db_session, "engagement_ending")
    first = await run_once(Factory(), 3600)
    second = await run_once(Factory(), 3600)
    assert first is not None and len(first) == 1
    assert second is None
    assert "rw:claim:automation-schedule" in fake.keys


async def test_trigger_config_through_the_api(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/automations", json={"name": "ending", "trigger_type": "engagement_ending",
                                                "trigger_config": {"days": 3}, "actions": []})
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["trigger_config"] == {"days": 3}
    r = await client.put(f"/automations/{rid}", json={"trigger_config": {"days": 14}})
    assert r.json()["trigger_config"] == {"days": 14}
    r = await client.put(f"/automations/{rid}", json={"name": "renamed"})
    assert r.json()["trigger_config"] == {"days": 14}  # untouched when not sent
    r = await client.put(f"/automations/{rid}", json={"trigger_type": "created_finding"})
    assert r.json()["trigger_config"] is None
    r = await client.post("/automations", json={"name": "d", "trigger_type": "engagement_ending", "actions": []})
    assert r.json()["trigger_config"] == {"days": 7}
    assert (await client.post("/automations", json={"name": "x", "trigger_type": "engagement_ending",
                                                    "trigger_config": {"days": -1}})).status_code == 422
    # Personal rules have an actor filter these events can't meet.
    r = await client.post("/automations", json={"name": "p", "trigger_type": "phase_overdue", "is_personal": True})
    assert r.status_code == 400

    types = {t["value"]: t for t in (await client.get("/automations/trigger-types")).json()["trigger_types"]}
    assert types["engagement_ending"]["params"] == ["days"] and types["engagement_ending"]["scheduled"] is True
    assert types["created_finding"]["scheduled"] is False


async def test_dry_run_offers_due_occurrences(client, db_session, make_user, authenticate_as):
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session, end_date=datetime.utcnow() + timedelta(days=2))
    rule = await _rule(db_session, "engagement_ending", actions=[{"type": "notify_users", "user_ids": [admin.id]}])
    authenticate_as(admin)
    events = (await client.get(f"/automations/{rule.id}/test-events")).json()["items"]
    assert [e["engagement_id"] for e in events] == [eng.id] and events[0]["source"] == "schedule"
    out = (await client.post(f"/automations/{rule.id}/test", json={"event_id": events[0]["id"]})).json()
    assert out["would_fire"] is True and out["context"]["days_left"] == 2
    assert out["actions"][0]["params"]["recipients"][0]["id"] == admin.id
    assert await _fires(db_session, rule.id) == []
