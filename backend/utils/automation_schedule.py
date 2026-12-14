"""automation_schedule.py — time-based automation triggers.

A periodic job (``AUTOMATION_SCHEDULE_INTERVAL`` seconds, default hourly,
one worker at a time under a cluster claim) evaluates every enabled org rule
whose trigger is one of ``SCHEDULED_TRIGGERS``:

- ``engagement_ending``: the engagement's end date is today or within the
  rule's ``trigger_config.days`` days (default 7), and it isn't COMPLETED.
- ``phase_overdue``: an engagement phase's planned end date (the per-phase
  dates on the Planning tab, ``engagement_phases.planned_end``) has passed
  and the engagement hasn't moved past that phase (its status is that phase
  or an earlier one; PROPOSED counts as before every phase). COMPLETED and
  ON_HOLD engagements are skipped. An engagement with no dated phases falls
  back to its own end date (``phase`` = "ENGAGEMENT").
- ``cleanup_pending_at_reporting``: the engagement is in a reporting status
  (``REPORTING_STATUSES``: REPORTING; COMPLETED is the only later status and
  is excluded) with outstanding cleanup artifacts
  (``status_roles.CLEANUP_OUTSTANDING``: PENDING, PARTIALLY_CLEANED).

Each (rule, engagement, occurrence) fires once: ``automation_schedule_fires``
records it with an anchor (the date, or the status). A changed anchor (the
end / phase date moved) fires again; a row whose occurrence no longer
qualifies is deleted, so it fires again if it qualifies later. A due
occurrence whose conditions don't match isn't recorded and is re-evaluated
on the next pass. Fires go through automation_engine.evaluate_rule, so the
rule's conditions, actions and run log apply as for any other event.
"""

from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Engagement statuses in the order an engagement moves through them; a
# phase named after a status is "passed" once the engagement is beyond it.
STATUS_ORDER = ("PROPOSED", "SCOPING", "PLANNING", "IN_PROGRESS", "REPORTING", "COMPLETED")
REPORTING_STATUSES = ("REPORTING",)
ENGAGEMENT_OCCURRENCE = "engagement"


def schedule_interval() -> int:
    try:
        return max(300, int(os.getenv("AUTOMATION_SCHEDULE_INTERVAL", "3600")))
    except ValueError:
        return 3600


def _value(v: Any) -> Any:
    return getattr(v, "value", v)


def _day(dt: Optional[datetime]) -> Optional[date]:
    if dt is None:
        return None
    return dt.date() if isinstance(dt, datetime) else dt


def ending_days(rule: Any) -> int:
    from models.automation import DEFAULT_ENDING_DAYS
    cfg = getattr(rule, "trigger_config", None) or {}
    try:
        days = int(cfg.get("days", DEFAULT_ENDING_DAYS))
    except (TypeError, ValueError, AttributeError):
        return DEFAULT_ENDING_DAYS
    return max(0, min(days, 365))


def _context(trigger: str, eng: Any, details: str, **fields: Any) -> Dict[str, Any]:
    return {
        "action": trigger,
        "resource_type": "engagement",
        "resource_id": eng.id,
        "resource_name": eng.name,
        "engagement_id": eng.id,
        "user_id": None,
        "details": details,
        "status": _value(eng.status),
        **fields,
    }


def _plural_days(n: int) -> str:
    return f"{n} day{'' if n == 1 else 's'}"


async def due_occurrences(db: AsyncSession, rule: Any, today: date,
                          engagement_ids: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    """The occurrences of ``rule``'s trigger that qualify today, each
    {"engagement_id", "occurrence", "anchor", "context"}. Limited to the
    rule's engagement when it is scoped, and to ``engagement_ids`` when
    given (the dry run passes the caller's viewable ones)."""
    from models.engagement import Engagement, EngagementStatus
    from utils import status_roles

    trigger = rule.trigger_type
    q = select(Engagement).where(Engagement.status != status_roles.ENGAGEMENT_TERMINAL)
    if rule.engagement_id:
        q = q.where(Engagement.id == rule.engagement_id)
    if engagement_ids is not None:
        ids = sorted(set(engagement_ids))
        if not ids:
            return []
        q = q.where(Engagement.id.in_(ids))

    out: List[Dict[str, Any]] = []
    if trigger == "engagement_ending":
        days = ending_days(rule)
        start = datetime.combine(today, datetime.min.time())
        rows = (await db.execute(q.where(
            Engagement.end_date.isnot(None),
            Engagement.end_date >= start,
            Engagement.end_date < start + timedelta(days=days + 1),
        ).order_by(Engagement.end_date))).scalars().all()
        for eng in rows:
            end = _day(eng.end_date)
            days_left = (end - today).days
            out.append({
                "engagement_id": eng.id, "occurrence": ENGAGEMENT_OCCURRENCE, "anchor": end.isoformat(),
                "context": _context(trigger, eng,
                                    f"{eng.name} ends on {end.isoformat()} ({_plural_days(days_left)} left)",
                                    days_left=days_left, end_date=end.isoformat()),
            })

    elif trigger == "phase_overdue":
        from models.engagement_phase import EngagementPhase
        rows = (await db.execute(q.where(Engagement.status != status_roles.ENGAGEMENT_ON_HOLD)
                                 .order_by(Engagement.name))).scalars().all()
        if not rows:
            return out
        phases: Dict[str, List[Any]] = {}
        for ph in (await db.execute(
            select(EngagementPhase)
            .where(EngagementPhase.engagement_id.in_([e.id for e in rows]))
            .order_by(EngagementPhase.sort_order)
        )).scalars().all():
            phases.setdefault(ph.engagement_id, []).append(ph)
        for eng in rows:
            status = _value(eng.status)
            pos = STATUS_ORDER.index(status) if status in STATUS_ORDER else None
            dated = [p for p in phases.get(eng.id, []) if p.planned_end is not None]
            if dated:
                for ph in dated:
                    end = _day(ph.planned_end)
                    if end >= today:
                        continue
                    phase_pos = STATUS_ORDER.index(ph.phase_name) if ph.phase_name in STATUS_ORDER else None
                    # Moved past this phase: not overdue. An unknown phase name
                    # can't be placed, so it counts until the engagement completes.
                    if pos is not None and phase_pos is not None and pos > phase_pos:
                        continue
                    overdue = (today - end).days
                    out.append({
                        "engagement_id": eng.id, "occurrence": ph.id, "anchor": end.isoformat(),
                        "context": _context(trigger, eng,
                                            f"{eng.name}: phase {ph.phase_name} was due {end.isoformat()} "
                                            f"({_plural_days(overdue)} overdue)",
                                            phase=ph.phase_name, days_overdue=overdue,
                                            planned_end=end.isoformat()),
                    })
            elif eng.end_date is not None and _day(eng.end_date) < today:
                end = _day(eng.end_date)
                overdue = (today - end).days
                out.append({
                    "engagement_id": eng.id, "occurrence": ENGAGEMENT_OCCURRENCE, "anchor": end.isoformat(),
                    "context": _context(trigger, eng,
                                        f"{eng.name} was due to end {end.isoformat()} "
                                        f"({_plural_days(overdue)} overdue)",
                                        phase="ENGAGEMENT", days_overdue=overdue, planned_end=end.isoformat()),
                })

    elif trigger == "cleanup_pending_at_reporting":
        from models.cleanup_artifact import CleanupArtifact
        pending = (
            select(CleanupArtifact.engagement_id, func.count(CleanupArtifact.id).label("n"))
            .where(CleanupArtifact.status.in_(list(status_roles.CLEANUP_OUTSTANDING)))
            .group_by(CleanupArtifact.engagement_id)
            .subquery()
        )
        rows = (await db.execute(
            q.add_columns(pending.c.n)
            .join(pending, pending.c.engagement_id == Engagement.id)
            .where(Engagement.status.in_([EngagementStatus(s) for s in REPORTING_STATUSES]), pending.c.n > 0)
            .order_by(Engagement.name)
        )).all()
        for eng, n in rows:
            out.append({
                "engagement_id": eng.id, "occurrence": ENGAGEMENT_OCCURRENCE, "anchor": _value(eng.status),
                "context": _context(trigger, eng,
                                    f"{eng.name} is in {_value(eng.status)} with {n} cleanup "
                                    f"item{'' if n == 1 else 's'} outstanding",
                                    pending_cleanup=int(n)),
            })
    return out


async def run_scheduled_triggers(db: AsyncSession, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """One pass of the scheduler; returns what fired. Commits the session
    after each fire (and after the re-arm cleanup), so one failing rule
    doesn't lose the others' records. Idempotent: a second pass on the same
    day fires nothing new."""
    from models.automation import AutomationRule, AutomationScheduleFire, SCHEDULED_TRIGGERS
    from utils import automation_engine

    today = today or datetime.utcnow().date()
    rule_ids = list((await db.execute(
        select(AutomationRule.id).where(
            AutomationRule.trigger_type.in_(SCHEDULED_TRIGGERS),
            AutomationRule.is_enabled.is_(True),
            # Personal rules need an actor (the owner) and these events have none.
            AutomationRule.owner_user_id.is_(None),
        ).order_by(AutomationRule.created_at, AutomationRule.id)
    )).scalars().all())

    fired: List[Dict[str, Any]] = []
    for rule_id in rule_ids:
        # get() reloads a rule a rollback expired; only plain values are
        # kept across commits / rollbacks below.
        rule = await db.get(AutomationRule, rule_id)
        if rule is None or not rule.is_enabled or rule.trigger_type not in SCHEDULED_TRIGGERS:
            continue
        trigger = rule.trigger_type
        try:
            occurrences = await due_occurrences(db, rule, today)
            existing = {
                (r.engagement_id, r.occurrence): (r.id, r.anchor)
                for r in (await db.execute(
                    select(AutomationScheduleFire.id, AutomationScheduleFire.engagement_id,
                           AutomationScheduleFire.occurrence, AutomationScheduleFire.anchor).where(
                        AutomationScheduleFire.rule_id == rule_id,
                        AutomationScheduleFire.trigger_type == trigger,
                    )
                )).all()
            }
            due_keys = {(o["engagement_id"], o["occurrence"]) for o in occurrences}
            # Re-arm: an occurrence that no longer qualifies may fire again later.
            stale = [fid for key, (fid, _a) in existing.items() if key not in due_keys]
            if stale:
                await db.execute(delete(AutomationScheduleFire).where(AutomationScheduleFire.id.in_(stale)))
                await db.commit()
        except Exception as e:
            logger.warning("[Automation schedule] rule %s: occurrence scan failed: %s", rule_id, e)
            await db.rollback()
            continue

        for occ in occurrences:
            key = (occ["engagement_id"], occ["occurrence"])
            prev = existing.get(key)
            if prev is not None and prev[1] == occ["anchor"]:
                continue  # already fired for this date / status
            rule = await db.get(AutomationRule, rule_id)
            if rule is None:
                break
            ctx = occ["context"]
            if not automation_engine.rule_in_scope(rule, ctx):
                continue
            if not automation_engine._all_conditions_match(rule.conditions or [], ctx):
                continue  # not recorded: re-evaluated next pass
            # Claim the occurrence before firing: the unique key (new row) or
            # the anchor compare (re-armed row) keeps a second worker (Redis
            # down, so no claim) from firing it too.
            try:
                if prev is not None:
                    res = await db.execute(
                        update(AutomationScheduleFire)
                        .where(AutomationScheduleFire.id == prev[0], AutomationScheduleFire.anchor == prev[1])
                        .values(anchor=occ["anchor"], fired_at=datetime.utcnow())
                    )
                    if res.rowcount != 1:
                        continue
                else:
                    async with db.begin_nested():
                        db.add(AutomationScheduleFire(
                            rule_id=rule_id, engagement_id=occ["engagement_id"], trigger_type=trigger,
                            occurrence=occ["occurrence"], anchor=occ["anchor"],
                        ))
                        await db.flush()
            except IntegrityError:
                logger.info("[Automation schedule] rule %s / %s already claimed", rule_id, key)
                continue
            try:
                summary = await automation_engine.evaluate_rule(db, rule, trigger, ctx)
                await db.commit()
            except Exception as e:
                logger.warning("[Automation schedule] rule %s on engagement %s failed: %s",
                               rule_id, occ["engagement_id"], e)
                await db.rollback()
                continue
            fired.append({"rule_id": rule_id, "trigger_type": trigger, "engagement_id": occ["engagement_id"],
                          "occurrence": occ["occurrence"], "anchor": occ["anchor"],
                          "status": (summary or {}).get("status")})
    return fired


async def run_once(session_factory, interval: Optional[int] = None) -> Optional[List[Dict[str, Any]]]:
    """One scheduler pass if this worker wins the cluster claim (it expires a
    minute before the next pass, so a dead worker's turn passes on); None
    when another worker has it. Without Redis every worker runs, and the
    fire table's unique key still keeps an occurrence to one fire."""
    from utils.cluster import claim
    interval = interval or schedule_interval()
    if not await claim("automation-schedule", max(60, interval - 60)):
        return None
    async with session_factory() as db:
        return await run_scheduled_triggers(db)


async def schedule_loop(session_factory) -> None:
    """Every AUTOMATION_SCHEDULE_INTERVAL seconds, one worker runs a pass."""
    import asyncio

    interval = schedule_interval()
    logger.info("[Automation schedule] time-based triggers every %ss", interval)
    await asyncio.sleep(90)
    while True:
        try:
            fired = await run_once(session_factory, interval)
            if fired:
                logger.info("[Automation schedule] %d rule fire(s)", len(fired))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("[Automation schedule] pass failed: %s", e)
        await asyncio.sleep(interval)
