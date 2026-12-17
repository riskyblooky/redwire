
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from utils import listing
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from typing import List, Optional
from datetime import datetime

from database import get_db
from models.user import User
from models.automation import AutomationRule, AutomationRun, TRIGGER_TYPES, SCHEDULED_TRIGGERS, DEFAULT_ENDING_DAYS
from models.permission import Permission
from auth.dependencies import get_current_user
from auth.permissions import has_global_permission
from auth.rbac import check_engagement_permission, permission_denied, writes_every_engagement
from rate_limit import limiter
from utils.automation_secrets import MaskedSecretError, mask_actions, restore_webhook_secrets

# UUID-shape used by every PK in this codebase (`str(uuid.uuid4())`).
from schemas.automation import (
    ActionSchema,
    AutomationCreate,
    AutomationUpdate,
)
# Pragmatic email-shape — strict enough to catch "I forgot the @" and
# "I pasted a username", loose enough not to litigate RFC 5322.


from schemas.automation import (
    AutomationDryRunResponse,
    AutomationRuleResponse,
    AutomationRunLogEntry,
    AutomationRunResponse,
    AutomationTestEvents,
    AutomationTestRequest,
    TriggerConfig,
    TriggerTypes,
)
from schemas.page import Page

router = APIRouter(prefix="/automations", tags=["automations"])


# Run-log rows with no engagement: the record types a reader may still see,
# and the global permission that shows them (None = the rule itself, which
# the reader can already open). Every other engagement-less row is hidden.
_NO_ENGAGEMENT_TYPES = {"automation": None, "infra_domain": Permission.INFRA_VIEW,
                        "infra_item": Permission.INFRA_VIEW}


async def _run_record_visible(db: AsyncSession, user: User):
    """SQL truth value: the run's record (name and id) is one the reader may
    view. The dry run's rule (utils.automation_dry_run): on an engagement,
    the record type's *_view there (engagement_view for other types);
    without one, only the rule itself and infrastructure (infra_view). A
    run fired by a rule the reader can open still names a record from an
    engagement they can't, so the log redacts it and search skips it."""
    from sqlalchemy import and_, false, or_, true
    from auth.rbac import scope_filter, type_view_permissions

    def scoped(perm):
        clause = scope_filter(user, AutomationRun.engagement_id, perm)
        return true() if clause is None else clause

    by_perm: dict = {}
    for rtype, perm in type_view_permissions().items():
        by_perm.setdefault(perm, []).append(rtype)
    typed = [and_(AutomationRun.resource_type.in_(types), scoped(perm)) for perm, types in by_perm.items()]
    other = and_(or_(AutomationRun.resource_type.is_(None),
                     AutomationRun.resource_type.notin_(list(type_view_permissions()))),
                 scoped(Permission.ENGAGEMENT_VIEW))
    no_eng = []
    for rtype, perm in _NO_ENGAGEMENT_TYPES.items():
        if perm is None or await has_global_permission(user, perm, db):
            no_eng.append(AutomationRun.resource_type == rtype)
    return or_(
        and_(AutomationRun.engagement_id.isnot(None), or_(*typed, other)),
        and_(AutomationRun.engagement_id.is_(None), or_(*no_eng) if no_eng else false()),
    )


def _redacted_run(run: AutomationRun, visible: bool) -> dict:
    item = AutomationRunResponse.model_validate(run).model_dump()
    if not visible:
        item.update(resource_name=None, resource_id=None)
    return item


# ── schemas ───────────────────────────────────────────────────────────


async def _assert_user_ids_exist(actions: List[ActionSchema], db: AsyncSession) -> None:
    """Confirm every `user_ids` UUID across the action list points at a real
    User row. Typo guard at rule-save time — recipient lists themselves are
    intended by design, not a security boundary. GHSA-3ccf-qpj4-vpx8
    follow-up."""
    requested: set[str] = set()
    for a in actions:
        if a.user_ids:
            requested.update(a.user_ids)
    if not requested:
        return
    result = await db.execute(select(User.id).where(User.id.in_(requested)))
    found = {row[0] for row in result.all()}
    missing = sorted(requested - found)
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown user_id(s) in action recipients: {missing}",
        )


def _rule_to_dict(rule: AutomationRule) -> dict:
    return {
        "id": rule.id,
        "name": rule.name,
        "description": rule.description,
        "trigger_type": rule.trigger_type,
        "conditions": rule.conditions or [],
        # Webhook URLs / header values are credentials: masked (utils/automation_secrets).
        "actions": mask_actions(rule.actions),
        "is_enabled": rule.is_enabled,
        "created_by": rule.created_by,
        "engagement_id": rule.engagement_id,
        "owner_user_id": rule.owner_user_id,
        "is_personal": rule.owner_user_id is not None,
        "created_at": rule.created_at.isoformat() if rule.created_at else None,
        "updated_at": rule.updated_at.isoformat() if rule.updated_at else None,
        "last_triggered_at": rule.last_triggered_at.isoformat() if rule.last_triggered_at else None,
        "trigger_count": rule.trigger_count or 0,
        "trigger_config": rule.trigger_config,
    }


async def _with_last_runs(db: AsyncSession, rows: list[dict]) -> list[dict]:
    """Add each rule's newest run (status, time) from the run log: one
    DISTINCT ON query for the whole page."""
    ids = [r["id"] for r in rows]
    if not ids:
        return rows
    latest = (await db.execute(
        select(AutomationRun.rule_id, AutomationRun.status, AutomationRun.started_at)
        .where(AutomationRun.rule_id.in_(ids))
        .order_by(AutomationRun.rule_id, AutomationRun.started_at.desc(), AutomationRun.id.desc())
        .distinct(AutomationRun.rule_id)
    )).all()
    by_rule = {r.rule_id: r for r in latest}
    for row in rows:
        run = by_rule.get(row["id"])
        row["last_run_status"] = run.status if run else None
        row["last_run_at"] = run.started_at if run else None
    return rows


def _trigger_config_to_store(trigger_type: str, config: Optional[TriggerConfig], stored: Optional[dict]) -> Optional[dict]:
    """The trigger_config column for ``trigger_type``: only the parameters
    that trigger takes (TRIGGER_TYPES[...]["params"]), defaulted; None for
    a trigger without any."""
    params = TRIGGER_TYPES.get(trigger_type, {}).get("params") or []
    if "days" not in params:
        return None
    days = config.days if config is not None and config.days is not None else (stored or {}).get("days")
    return {"days": int(days) if days is not None else DEFAULT_ENDING_DAYS}


def _actions_to_store(actions: List[ActionSchema], stored: Optional[list]) -> list[dict]:
    """The submitted org-rule actions as stored JSON, with masked webhook
    secrets the editor sent back swapped for the saved values."""
    try:
        return restore_webhook_secrets([a.model_dump(exclude_none=True) for a in actions], stored)
    except MaskedSecretError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _extract_personal_message(actions: List[ActionSchema]) -> Optional[str]:
    """Pull the operator-supplied ``message`` off a personal rule's action
    list, if any. Personal rules only support one implicit action (notify
    self); the caller may pass a custom message via the same
    :class:`ActionSchema` shape as an org rule."""
    for a in actions:
        if a.message:
            return a.message
    return None


# ── endpoints ─────────────────────────────────────────────────────────

@router.get("/trigger-types", response_model=TriggerTypes)
async def get_trigger_types(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List all available trigger types with their filterable fields.

    Any signed-in user: personal rules are open to everyone and their editor
    picks from this list, which is the static trigger catalogue (no rule or
    engagement data). It needed automation_view, so without that the
    personal-rule editor offered no triggers at all."""
    return {
        "trigger_types": [
            {"value": key, **val}
            for key, val in TRIGGER_TYPES.items()
        ]
    }


@router.get("", response_model=Page[AutomationRuleResponse])
async def list_rules(
    response: Response,
    scope: str = "org",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: listing.ListParams = Depends(listing.list_params()),
    trigger_type: Optional[List[str]] = Query(None),
    is_enabled: Optional[bool] = Query(None),
):
    """List automation rules.

    ``scope=org`` (default): every org-scope rule (owner_user_id IS NULL).
    Requires AUTOMATION_VIEW — the same gate as opening one rule, and
    AUTOMATION_EDIT edits any of them, so the list no longer hides other
    authors' rules from non-admins.

    ``scope=personal``: rules owned by the current user. No AUTOMATION_VIEW
    check — personal rules belong to their owner regardless of the org
    permission grid.
    """
    if scope == "personal":
        filters = [AutomationRule.owner_user_id == current_user.id]
    else:
        if not await has_global_permission(current_user, Permission.AUTOMATION_VIEW, db):
            raise permission_denied(Permission.AUTOMATION_VIEW, "view org automation rules")
        filters = [AutomationRule.owner_user_id.is_(None)]
    if trigger_type:
        filters.append(AutomationRule.trigger_type.in_(trigger_type))
    if is_enabled is not None:
        filters.append(AutomationRule.is_enabled.is_(is_enabled))
    if page.q:
        filters.append(listing.search_clause(page.q, [AutomationRule.name, AutomationRule.description]))
    sortable = {"created_at": AutomationRule.created_at, "name": func.lower(AutomationRule.name),
                "trigger_type": AutomationRule.trigger_type, "last_triggered_at": AutomationRule.last_triggered_at,
                "trigger_count": AutomationRule.trigger_count}
    rank = listing.search_rank(page.q, [AutomationRule.name]) if page.q else None
    order = listing.order_keys(page, sortable, default="created_at", default_descending=True,
                               pk=AutomationRule.id, rank=rank)
    rows = await listing.count_and_page(db, response, select(AutomationRule).where(*filters), page,
                                        count_from=AutomationRule, filters=filters, order=order)
    # Every rule when no limit is sent; the total is in the body and X-Total-Count.
    return listing.page(await _with_last_runs(db, [_rule_to_dict(r[0]) for r in rows]), page)


@router.get("/runs", response_model=Page[AutomationRunLogEntry])
async def list_all_runs(
    response: Response,
    status_filter: Optional[List[str]] = Query(None, alias="status"),
    trigger_type: Optional[List[str]] = Query(None),
    rule_id: Optional[str] = Query(None, max_length=64),
    scope: Optional[str] = Query(None, pattern="^(org|personal)$"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: listing.ListParams = Depends(listing.list_params(default_limit=50)),
):
    """Every rule's run log in one list, newest first. Covers the rules the
    caller can open: org rules with automation_view, plus their own
    personal rules (never anyone else's). ``scope`` narrows to one side;
    ``q`` searches the rule name and the record the run fired on."""
    can_org = await has_global_permission(current_user, Permission.AUTOMATION_VIEW, db)
    own = AutomationRule.owner_user_id == current_user.id
    org = AutomationRule.owner_user_id.is_(None)
    if scope == "org":
        if not can_org:
            raise permission_denied(Permission.AUTOMATION_VIEW, "view org automation runs")
        visible = org
    elif scope == "personal":
        visible = own
    else:
        visible = (org | own) if can_org else own
    filters = [visible]
    if status_filter:
        filters.append(AutomationRun.status.in_([s.upper() for s in status_filter]))
    if trigger_type:
        filters.append(AutomationRun.trigger_type.in_(trigger_type))
    if rule_id:
        filters.append(AutomationRun.rule_id == rule_id)
    shown = await _run_record_visible(db, current_user)
    if page.q:
        # A hidden record's name must not match either (its existence leaks).
        from sqlalchemy import and_, or_
        filters.append(or_(listing.search_clause(page.q, [AutomationRule.name]),
                           and_(shown, listing.search_clause(page.q, [AutomationRun.resource_name]))))
    joined = AutomationRun.__table__.join(AutomationRule.__table__, AutomationRun.rule_id == AutomationRule.id)
    query = (select(AutomationRun, AutomationRule.name, AutomationRule.owner_user_id, shown.label("shown"))
             .join(AutomationRule, AutomationRun.rule_id == AutomationRule.id).where(*filters))
    order = listing.order_keys(page, {"started_at": AutomationRun.started_at,
                                      "rule": func.lower(AutomationRule.name),
                                      "status": AutomationRun.status},
                               default="started_at", default_descending=True, pk=AutomationRun.id)
    rows = await listing.count_and_page(db, response, query, page, count_from=joined, filters=filters, order=order)
    items = []
    for run, name, owner, visible in rows:
        item = _redacted_run(run, bool(visible))
        item.update(rule_name=name, rule_is_personal=owner is not None)
        items.append(item)
    return listing.page(items, page)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=AutomationRuleResponse)
async def create_rule(
    data: AutomationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create a new automation rule."""
    if data.trigger_type not in TRIGGER_TYPES:
        raise HTTPException(status_code=400, detail=f"Unknown trigger type: {data.trigger_type}")

    # ── Personal rule path ────────────────────────────────────────────
    # Personal rules ignore AUTOMATION_CREATE (any user may subscribe
    # themselves to their own events). The action is forced to a single
    # notify-self so an operator can't set up broadcast / webhook / email
    # actions under the "personal" banner.
    if data.is_personal:
        if data.trigger_type in SCHEDULED_TRIGGERS:
            raise HTTPException(status_code=400, detail="Time-based triggers have no actor, so a personal rule "
                                "can't use them; create an org rule instead.")
        if data.engagement_id is not None:
            raise HTTPException(status_code=400, detail="Personal rules must not set engagement_id; filter by "
                "engagement via a condition instead.",
            )

        message = _extract_personal_message(data.actions)
        forced_actions = [
            {
                "type": "notify_users",
                "user_ids": [current_user.id],
                **({"message": message} if message else {}),
            }
        ]

        rule = AutomationRule(
            name=data.name,
            description=data.description,
            trigger_type=data.trigger_type,
            conditions=[c.model_dump() for c in data.conditions],
            actions=forced_actions,
            is_enabled=data.is_enabled,
            created_by=current_user.id,
            engagement_id=None,
            owner_user_id=current_user.id,
        )
        db.add(rule)
        await db.commit()
        await db.refresh(rule)
        return _rule_to_dict(rule)

    # ── Org rule path (existing semantics) ────────────────────────────
    if not await has_global_permission(current_user, Permission.AUTOMATION_CREATE, db):
        raise permission_denied(Permission.AUTOMATION_CREATE, "create org automation rules")

    # GHSA-jvcx-44v2-gc9m: gate the rule's scope.
    is_admin = writes_every_engagement(current_user)
    if data.engagement_id is None:
        # Global rule (fires on every engagement) — must be able to see all
        # engagements. Admin role passes via has_global_permission's bypass.
        if not await has_global_permission(current_user, Permission.VIEW_ALL_ENGAGEMENTS, db):
            raise HTTPException(status_code=403, detail="Creating a global automation rule requires the 'view_all_engagements' permission.",
            )
    else:
        # Engagement-scoped rule — caller must be able to see the target.
        # Admin/lead roles bypass per the codebase-wide pattern.
        if not is_admin and not await check_engagement_permission(
            current_user.id, data.engagement_id, Permission.ENGAGEMENT_VIEW.value, db
        ):
            raise HTTPException(status_code=403, detail="You do not have access to the engagement this rule would scope to.",
            )

    await _assert_user_ids_exist(data.actions, db)

    rule = AutomationRule(
        name=data.name,
        description=data.description,
        trigger_type=data.trigger_type,
        conditions=[c.model_dump() for c in data.conditions],
        actions=_actions_to_store(data.actions, None),
        is_enabled=data.is_enabled,
        created_by=current_user.id,
        engagement_id=data.engagement_id,
        trigger_config=_trigger_config_to_store(data.trigger_type, data.trigger_config, None),
    )
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return _rule_to_dict(rule)


async def _load_rule_for_action(
    rule_id: str,
    action_permission: Permission,
    db: AsyncSession,
    current_user: User,
) -> AutomationRule:
    """Resolve ``rule_id`` and enforce access for a mutating/read op.

    Personal rules (owner_user_id set) are only accessible to their owner —
    AUTOMATION_* permissions do not open them to admins, and their owner
    does not need AUTOMATION_* to touch them. Org rules use the existing
    global permission grid.
    """
    result = await db.execute(select(AutomationRule).where(AutomationRule.id == rule_id))
    rule = result.scalar_one_or_none()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")

    if rule.owner_user_id is not None:
        if rule.owner_user_id != current_user.id:
            # Do not leak the personal rule's existence via a 403 that a 404
            # wouldn't also produce.
            raise HTTPException(status_code=404, detail="Rule not found")
        return rule

    if not await has_global_permission(current_user, action_permission, db):
        raise permission_denied(action_permission, "do this to automation rules")
    return rule


@router.get("/{rule_id}", response_model=AutomationRuleResponse)
async def get_rule(
    rule_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get a single automation rule."""
    rule = await _load_rule_for_action(rule_id, Permission.AUTOMATION_VIEW, db, current_user)
    return (await _with_last_runs(db, [_rule_to_dict(rule)]))[0]


@router.put("/{rule_id}", response_model=AutomationRuleResponse)
async def update_rule(
    rule_id: str,
    data: AutomationUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update an automation rule."""
    rule = await _load_rule_for_action(rule_id, Permission.AUTOMATION_EDIT, db, current_user)
    from utils.partial_update import sent_fields
    sent = sent_fields(data, required=("name", "trigger_type", "conditions", "actions", "is_enabled"))

    if "name" in sent:
        rule.name = data.name
    if "description" in sent:
        rule.description = data.description
    if "trigger_type" in sent:
        if data.trigger_type not in TRIGGER_TYPES:
            raise HTTPException(status_code=400, detail=f"Unknown trigger type: {data.trigger_type}")
        if rule.owner_user_id is not None and data.trigger_type in SCHEDULED_TRIGGERS:
            raise HTTPException(status_code=400, detail="Time-based triggers have no actor, so a personal rule "
                                "can't use them; create an org rule instead.")
        rule.trigger_type = data.trigger_type
    if "trigger_type" in sent or "trigger_config" in sent:
        rule.trigger_config = _trigger_config_to_store(
            rule.trigger_type, data.trigger_config if "trigger_config" in sent else None, rule.trigger_config)
    if "conditions" in sent:
        rule.conditions = [c.model_dump() for c in data.conditions]
    if "actions" in sent:
        if rule.owner_user_id is not None:
            # Personal rules keep the notify-self action shape regardless of
            # what the client sends. Pull only the optional message override.
            message = _extract_personal_message(data.actions)
            rule.actions = [
                {
                    "type": "notify_users",
                    "user_ids": [rule.owner_user_id],
                    **({"message": message} if message else {}),
                }
            ]
        else:
            await _assert_user_ids_exist(data.actions, db)
            rule.actions = _actions_to_store(data.actions, rule.actions)
    if "is_enabled" in sent:
        rule.is_enabled = data.is_enabled

    rule.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(rule)
    return _rule_to_dict(rule)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(
    rule_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an automation rule."""
    rule = await _load_rule_for_action(rule_id, Permission.AUTOMATION_DELETE, db, current_user)
    await db.delete(rule)
    await db.commit()


@router.post("/{rule_id}/enable", response_model=AutomationRuleResponse)
async def enable_rule(
    rule_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Enable a rule (idempotent)."""
    return await _set_rule_enabled(rule_id, True, db, current_user)


@router.post("/{rule_id}/disable", response_model=AutomationRuleResponse)
async def disable_rule(
    rule_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Disable a rule (idempotent)."""
    return await _set_rule_enabled(rule_id, False, db, current_user)


async def _set_rule_enabled(rule_id: str, enabled: bool, db, current_user):
    # Explicit state: the old /toggle flipped, so a retried request undid itself.
    rule = await _load_rule_for_action(rule_id, Permission.AUTOMATION_EDIT, db, current_user)
    if bool(rule.is_enabled) != enabled:
        rule.is_enabled = enabled
        rule.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(rule)
    return _rule_to_dict(rule)


@router.post("/{rule_id}/run", response_model=AutomationRuleResponse)
@limiter.limit("30/minute")
async def run_rule(
    request: Request,
    rule_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manually execute a rule's actions immediately, skipping condition
    evaluation. Rate-limited (GHSA-3ccf-qpj4-vpx8 follow-up) so an admin
    or TeamLead can't flood a victim's notification tray + WebSocket
    by hammering this endpoint."""
    rule = await _load_rule_for_action(rule_id, Permission.AUTOMATION_EDIT, db, current_user)

    from utils.automation_engine import execute_rule_actions

    context = {
        "action": "manual",
        "resource_type": "automation",
        "resource_name": rule.name,
        "resource_id": rule.id,
        "details": f"Manually triggered by {current_user.username}",
        "user_id": current_user.id,
        "engagement_id": None,
    }

    await execute_rule_actions(db, rule, context, trigger_type="manual")
    await db.commit()
    await db.refresh(rule)
    return _rule_to_dict(rule)


# ── run history and dry run ───────────────────────────────────────────

@router.get("/{rule_id}/runs", response_model=Page[AutomationRunResponse])
async def list_rule_runs(
    rule_id: str,
    response: Response,
    status_filter: Optional[List[str]] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: listing.ListParams = Depends(listing.list_params(default_limit=50)),
):
    """The rule's run log, newest first: one row per firing with the
    per-action results. Same gate as viewing the rule (automation_view; a
    personal rule's owner)."""
    await _load_rule_for_action(rule_id, Permission.AUTOMATION_VIEW, db, current_user)
    filters = [AutomationRun.rule_id == rule_id]
    if status_filter:
        filters.append(AutomationRun.status.in_([s.upper() for s in status_filter]))
    order = listing.order_keys(page, {"started_at": AutomationRun.started_at}, default="started_at",
                               default_descending=True, pk=AutomationRun.id)
    shown = await _run_record_visible(db, current_user)
    rows = await listing.count_and_page(db, response, select(AutomationRun, shown.label("shown")).where(*filters),
                                        page, count_from=AutomationRun, filters=filters, order=order)
    return listing.page([_redacted_run(run, bool(visible)) for run, visible in rows], page)


@router.get("/{rule_id}/test-events", response_model=AutomationTestEvents)
async def list_test_events(
    rule_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Recent events a dry run can use: activity-log entries matching the
    rule's trigger and scope that the caller may view, or, for a time-based
    trigger, today's qualifying occurrences on engagements the caller can
    view. Same gate as the dry run (automation_edit)."""
    rule = await _load_rule_for_action(rule_id, Permission.AUTOMATION_EDIT, db, current_user)
    from utils.automation_dry_run import candidate_events
    return {"items": await candidate_events(db, current_user, rule)}


@router.post("/{rule_id}/test", response_model=AutomationDryRunResponse)
@limiter.limit("30/minute")
async def test_rule(
    request: Request,
    rule_id: str,
    data: Optional[AutomationTestRequest] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Dry run: evaluate the rule's conditions against an event and report
    which actions would run with what resolved parameters (recipients,
    rendered message / subject / body, masked webhook URL). Sends nothing
    and records nothing (no run log entry, no trigger count).

    ``event_id`` picks one of GET /{rule_id}/test-events; without it the
    newest candidate is used, or, when there is none (and for manual-only
    rules), a bare context with the rule's trigger and no resource. Same
    gate as running the rule (automation_edit)."""
    rule = await _load_rule_for_action(rule_id, Permission.AUTOMATION_EDIT, db, current_user)
    from utils import automation_dry_run
    from utils.automation_engine import preview_rule

    event_id = data.event_id if data else None
    found = None
    if event_id:
        found = await automation_dry_run.find_event(db, current_user, rule, event_id)
        if found is None:
            raise HTTPException(status_code=404, detail="Event not found for this rule")
    elif rule.trigger_type != "manual":
        candidates = await automation_dry_run.candidate_events(db, current_user, rule, limit=1)
        if candidates:
            found = await automation_dry_run.find_event(db, current_user, rule, candidates[0]["id"])

    if found is not None:
        event, context = found["event"], found["context"]
    else:
        event = None
        manual = rule.trigger_type == "manual"
        context = {
            "action": "manual" if manual else rule.trigger_type,
            "resource_type": "automation" if manual else None,
            "resource_id": rule.id if manual else None,
            "resource_name": rule.name if manual else None,
            "engagement_id": rule.engagement_id,
            "user_id": current_user.id,
            "details": f"Dry run by {current_user.username}",
        }

    # preview_rule only reads: no commit follows, so nothing it loaded is written.
    result = await preview_rule(db, rule, context)
    from utils.automation_engine import _jsonable
    return {"rule_id": rule_id, "dry_run": True, "recorded": False, "event": event,
            "context": _jsonable(context), **result}
