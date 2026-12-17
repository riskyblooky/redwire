"""automation_dry_run.py — the events a rule's dry run can be tested on.

``candidate_events`` lists recent events that match a rule's trigger and
scope and that the caller may view:

- event triggers: activity-log rows whose action produces the trigger
  (status-change and derived triggers come from the update action they are
  derived from), newest first. An engagement row is shown only when the
  caller may view that row's resource type there (the activity feed's
  rule); a row with no engagement only for infrastructure (domains and
  servers), to ``infra_view`` holders.
- time-based triggers: the occurrences that qualify today
  (utils.automation_schedule.due_occurrences) on engagements the caller can
  view, whether or not they already fired.

``event_context`` rebuilds the engine context for one of them. The activity
log doesn't store the event-time snapshot (severity, tags, status, ...), so
those fields are read from the resource as it is now; ``changes`` (the
before/after of an update) isn't available.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

SCHEDULE_EVENT_PREFIX = "sched:"
_SCAN = 300  # activity rows scanned per listing (before the visibility filter)

# Triggers that are not an activity action of their own: the action they
# are derived from (utils.collaboration._evaluate_automations).
TRIGGER_SOURCE_ACTIONS = {
    "finding_status_changed": ("updated_finding",),
    "engagement_status_changed": ("updated_engagement",),
    "cleanup_status_changed": ("updated_cleanup_artifact",),
    "executed_testcase": ("updated_testcase",),
    "domain_burned": ("updated_infra_domain",),
    "server_burned": ("updated_infra_item",),
}


def source_actions(trigger_type: str) -> tuple:
    return TRIGGER_SOURCE_ACTIONS.get(trigger_type, (trigger_type,))


def _value(v: Any) -> Any:
    return getattr(v, "value", v)


class _Visibility:
    """Per-caller cache of which activity rows they may see."""

    def __init__(self, db: AsyncSession, user: Any):
        self.db, self.user = db, user
        self._held: Dict[str, set] = {}
        self._infra: Optional[bool] = None

    async def can_see(self, engagement_id: Optional[str], resource_type: str) -> bool:
        from auth.rbac import engagement_permissions, sees_every_engagement, type_view_permissions
        from auth.permissions import has_global_permission
        from models.permission import Permission
        if not engagement_id:
            # Infrastructure (domains and servers) is global: infra_view.
            if resource_type not in ("infra_domain", "infra_item"):
                return False
            if self._infra is None:
                self._infra = await has_global_permission(self.user, Permission.INFRA_VIEW, self.db)
            return self._infra
        if sees_every_engagement(self.user):
            return True
        if engagement_id not in self._held:
            self._held[engagement_id] = await engagement_permissions(self.user, engagement_id, self.db)
        held = self._held[engagement_id]
        type_perms = type_view_permissions()
        if resource_type in type_perms:
            return type_perms[resource_type].value in held
        return Permission.ENGAGEMENT_VIEW.value in held


async def viewable_engagement_ids(db: AsyncSession, user: Any) -> Optional[set]:
    """Engagement ids the caller holds engagement_view on; None = all."""
    from auth.rbac import scope_filter
    from models.engagement import Engagement
    from models.permission import Permission
    clause = scope_filter(user, Engagement.id, Permission.ENGAGEMENT_VIEW)
    if clause is None:
        return None
    return set((await db.execute(select(Engagement.id).where(clause))).scalars().all())


def _activity_event(log: Any) -> Dict[str, Any]:
    return {
        "id": log.id, "source": "activity", "action": log.action,
        "resource_type": log.resource_type, "resource_id": log.resource_id,
        "resource_name": log.resource_name, "engagement_id": log.engagement_id,
        "details": log.details, "created_at": log.created_at,
    }


def _schedule_event(occ: Dict[str, Any]) -> Dict[str, Any]:
    ctx = occ["context"]
    return {
        "id": f"{SCHEDULE_EVENT_PREFIX}{occ['engagement_id']}:{occ['occurrence']}", "source": "schedule",
        "action": ctx["action"], "resource_type": "engagement", "resource_id": occ["engagement_id"],
        "resource_name": ctx.get("resource_name"), "engagement_id": occ["engagement_id"],
        "details": ctx.get("details"), "created_at": None,
    }


async def _due_for_caller(db: AsyncSession, user: Any, rule: Any) -> List[Dict[str, Any]]:
    from utils.automation_schedule import due_occurrences
    ids = await viewable_engagement_ids(db, user)
    return await due_occurrences(db, rule, datetime.utcnow().date(), engagement_ids=ids)


async def candidate_events(db: AsyncSession, user: Any, rule: Any, limit: int = 20) -> List[Dict[str, Any]]:
    from models.automation import SCHEDULED_TRIGGERS
    from models.discussion import ActivityLog

    if rule.trigger_type == "manual":
        return []
    if rule.trigger_type in SCHEDULED_TRIGGERS:
        return [_schedule_event(o) for o in (await _due_for_caller(db, user, rule))[:limit]]

    q = select(ActivityLog).where(ActivityLog.action.in_(list(source_actions(rule.trigger_type))))
    if rule.engagement_id:
        q = q.where(ActivityLog.engagement_id == rule.engagement_id)
    if rule.owner_user_id:
        q = q.where(ActivityLog.user_id == rule.owner_user_id)
    rows = (await db.execute(
        q.order_by(ActivityLog.created_at.desc(), ActivityLog.id).limit(_SCAN)
    )).scalars().all()
    vis = _Visibility(db, user)
    out = []
    for log in rows:
        if await vis.can_see(log.engagement_id, log.resource_type):
            out.append(_activity_event(log))
            if len(out) >= limit:
                break
    return out


async def find_event(db: AsyncSession, user: Any, rule: Any, event_id: str) -> Optional[Dict[str, Any]]:
    """The candidate event ``event_id`` with its engine context, or None
    when it doesn't exist, doesn't match the rule, or the caller can't see it."""
    from models.automation import SCHEDULED_TRIGGERS
    from models.discussion import ActivityLog

    if rule.trigger_type in SCHEDULED_TRIGGERS:
        if not event_id.startswith(SCHEDULE_EVENT_PREFIX):
            return None
        for occ in await _due_for_caller(db, user, rule):
            ev = _schedule_event(occ)
            if ev["id"] == event_id:
                return {"event": ev, "context": dict(occ["context"])}
        return None

    log = await db.get(ActivityLog, event_id)
    if log is None or log.action not in source_actions(rule.trigger_type):
        return None
    if rule.engagement_id and log.engagement_id != rule.engagement_id:
        return None
    if rule.owner_user_id and log.user_id != rule.owner_user_id:
        return None
    if not await _Visibility(db, user).can_see(log.engagement_id, log.resource_type):
        return None
    return {"event": _activity_event(log), "context": await activity_context(db, log)}


async def _current_fields(db: AsyncSession, resource_type: str, resource_id: str) -> Dict[str, Any]:
    """The condition fields of a resource as it is now (the activity log
    keeps no snapshot of them)."""
    from sqlalchemy.orm import selectinload
    if not resource_id:
        return {}
    if resource_type == "finding":
        from models.finding import Finding
        f = (await db.execute(select(Finding).where(Finding.id == resource_id)
                              .options(selectinload(Finding.tags)))).scalar_one_or_none()
        if f is None:
            return {}
        return {"severity": _value(f.severity), "status": _value(f.status),
                "cvss_score": float(f.cvss_score) if f.cvss_score is not None else None,
                "tags": [t.name.lower() for t in (f.tags or [])]}
    if resource_type == "testcase":
        from models.testcase import TestCase
        t = (await db.execute(select(TestCase).where(TestCase.id == resource_id)
                              .options(selectinload(TestCase.tags)))).scalar_one_or_none()
        if t is None:
            return {}
        return {"tags": [x.name.lower() for x in (t.tags or [])], "detection_result": _value(t.detection_result)}
    if resource_type == "asset":
        from models.asset import Asset
        a = await db.get(Asset, resource_id)
        return {"asset_type": a.asset_type or None} if a else {}
    if resource_type == "engagement":
        from models.engagement import Engagement
        e = await db.get(Engagement, resource_id)
        return {"status": _value(e.status)} if e else {}
    if resource_type == "cleanup_artifact":
        from models.cleanup_artifact import CleanupArtifact
        c = await db.get(CleanupArtifact, resource_id)
        return {"status": _value(c.status)} if c else {}
    if resource_type == "infra_domain":
        from models.infra_domain import InfraDomain
        d = await db.get(InfraDomain, resource_id)
        return {"status": _value(d.status)} if d else {}
    if resource_type == "infra_item":
        from models.infra_item import InfraItem
        i = await db.get(InfraItem, resource_id)
        return {"status": _value(i.status)} if i else {}
    return {}


async def activity_context(db: AsyncSession, log: Any) -> Dict[str, Any]:
    ctx: Dict[str, Any] = {
        "action": log.action,
        "resource_type": log.resource_type,
        "resource_id": log.resource_id,
        "resource_name": log.resource_name,
        "engagement_id": log.engagement_id,
        "user_id": log.user_id,
        "details": log.details,
    }
    ctx.update({k: v for k, v in (await _current_fields(db, log.resource_type, log.resource_id)).items()
                if v is not None})
    return ctx
