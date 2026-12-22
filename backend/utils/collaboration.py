from models.discussion import ActivityLog
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from typing import Optional, List, Dict, Any
import asyncio
import uuid
import json
import logging
import os
from datetime import datetime
from fastapi import WebSocket
from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

# Longest one WebSocket send may take before the socket is dropped (see
# ConnectionManager._deliver_local).
_SEND_TIMEOUT_S = 5.0


# ── Work that must wait for the commit ─────────────────────────────────
# A notification's live push and email describe a row the caller hasn't
# committed yet; sent at once, a rolled-back transaction still pinged
# the user about a notification that doesn't exist. Queue them on the
# session and start them when the outer transaction commits (dropped on
# rollback). Savepoint events are ignored, as in utils/storage_tx.py.

_POST_COMMIT_KEY = "collab_post_commit"


def _after_commit_do(db, make_coro) -> None:
    sync = getattr(db, "sync_session", db)
    sync.info.setdefault(_POST_COMMIT_KEY, []).append(make_coro)


async def _run_post_commit(make_coro) -> None:
    try:
        await make_coro()
    except Exception as e:
        logger.warning("post-commit notification work failed: %s", e)


def _spawn(loop, coro) -> None:
    from utils.tasks import spawn
    spawn(coro, name="after-commit", loop=loop)


@event.listens_for(Session, "after_commit")
def _collab_after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return
    pending = session.info.pop(_POST_COMMIT_KEY, None)
    if not pending:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # sync session outside an event loop: nothing to push to
        return
    for make_coro in pending:
        _spawn(loop, _run_post_commit(make_coro))


@event.listens_for(Session, "after_rollback")
def _collab_after_rollback(session: Session) -> None:
    if not session.in_nested_transaction():
        session.info.pop(_POST_COMMIT_KEY, None)


async def create_notification(
    db: AsyncSession,
    user_id: str,
    event_type: str,
    title: str,
    message: Optional[str] = None,
    link: Optional[str] = None,
    actor_id: Optional[str] = None,
    engagement_id: Optional[str] = None,
    skip_self_check: bool = False,
):
    """Create a persisted notification for a user.
    
    Checks user preferences and pushes via WebSocket if not site-muted.
    Skips if user_id == actor_id (don't notify yourself), unless skip_self_check is True.
    """
    if not skip_self_check and user_id == actor_id:
        return None

    from models.notification import Notification, NotificationPreference, EVENT_TYPES

    # Check preferences
    pref_result = await db.execute(
        select(NotificationPreference).where(
            NotificationPreference.user_id == user_id,
            NotificationPreference.event_type == event_type,
        )
    )
    pref = pref_result.scalar_one_or_none()
    site_muted = pref.site_muted if pref else False
    # Email is opt-in: absent a preference row (or an explicit choice), email
    # stays muted. Matches the NotificationPreference model + API default.
    email_muted = pref.email_muted if pref else True

    # Always persist the notification (user can view history)
    # id and created_at set here (not at flush) so the push payload is complete.
    # A site-muted event is stored already read: it used to skip only the live
    # toast, so it still raised the unread badge and topped the bell list.
    notif = Notification(
        id=str(uuid.uuid4()),
        created_at=datetime.utcnow(),
        is_read=site_muted,
        user_id=user_id,
        event_type=event_type,
        title=title,
        message=message,
        link=link,
        actor_id=actor_id,
        engagement_id=engagement_id,
    )
    db.add(notif)
    # Note: caller must commit

    # Push via WebSocket if not site-muted, once the row is committed.
    if not site_muted:
        payload = {
            "type": "notification",
            "notification": {
                "id": notif.id,
                "event_type": event_type,
                "title": title,
                "message": message,
                "link": link,
                "created_at": notif.created_at.isoformat(),
            },
        }
        _after_commit_do(db, lambda: manager.broadcast_to_resource("user", user_id, payload))

    # Email dispatch (opt-in per event via email_muted). Sent on a background
    # task with its own DB session so a slow SMTP relay never blocks the request
    # and a fan-out (notify_engagement_users looping N members) doesn't serialize
    # N SMTP round-trips into the response. send_email itself is a no-op when
    # SMTP is disabled, so this is safe even on installs that never configured mail.
    if not email_muted:
        try:
            from models.user import User
            urow = await db.execute(select(User.email).where(User.id == user_id))
            to_email = urow.scalar_one_or_none()
            if to_email:
                event_label = EVENT_TYPES.get(event_type, event_type)
                _after_commit_do(db, lambda: _dispatch_notification_email(
                    to_email=to_email,
                    subject=f"RedWire — {title}",
                    title=title,
                    message=message,
                    link=link,
                    heading=event_label,
                ))
        except Exception as e:
            logger.warning(f"Failed to queue notification email: {e}")

    return notif


async def _dispatch_notification_email(
    to_email: str,
    subject: str,
    title: str,
    message: Optional[str],
    link: Optional[str],
    heading: str,
):
    """Background sender for notification emails. Opens its own short-lived
    session (the request's session is closing by the time this runs) and
    resolves relative notification links to absolute URLs via FRONTEND_URL."""
    try:
        from database import AsyncSessionLocal
        from utils.email_service import send_notification_email

        abs_link = link
        if link and link.startswith("/"):
            from utils.site_url import frontend_url
            base = frontend_url()
            abs_link = f"{base}{link}"

        async with AsyncSessionLocal() as db:
            await send_notification_email(
                db,
                to_email=to_email,
                subject=subject,
                title=title,
                message=message,
                link=abs_link,
                heading=heading,
            )
    except Exception as e:
        logger.warning(f"Notification email send failed for {to_email}: {e}")


async def notify_engagement_users(
    db: AsyncSession,
    engagement_id: str,
    event_type: str,
    title: str,
    message: Optional[str] = None,
    link: Optional[str] = None,
    actor_id: Optional[str] = None,
):
    """Send a notification to all users assigned to an engagement (excluding the actor)."""
    from models.associations import EngagementAssignment

    result = await db.execute(
        select(EngagementAssignment.user_id).where(
            EngagementAssignment.engagement_id == engagement_id
        )
    )
    user_ids = [row[0] for row in result.all()]

    for uid in user_ids:
        await create_notification(
            db=db,
            user_id=uid,
            event_type=event_type,
            title=title,
            message=message,
            link=link,
            actor_id=actor_id,
            engagement_id=engagement_id,
        )


import re

# Usernames are [a-z0-9._-] (schemas.user._USERNAME_ALLOWED). \w+ stopped at
# the first dot, so "@john.doe" notified "john". The lookbehind skips e-mail
# addresses ("alice@example.com" used to mention "example"); trailing . _ -
# is sentence punctuation ("thanks @jane.").
_MENTION_RE = re.compile(r'(?<![\w.@])@([A-Za-z0-9][A-Za-z0-9._-]*)')


def _mentioned_usernames(content: str) -> set:
    names = set()
    for m in _MENTION_RE.finditer(content):
        name = m.group(1).rstrip("._-")
        if name:
            names.add(name.lower())
    return names


async def notify_mentions(
    db: AsyncSession,
    content: str,
    actor_id: str,
    title: str,
    message: Optional[str] = None,
    link: Optional[str] = None,
    engagement_id: Optional[str] = None,
):
    """Extract @username mentions from content and send notifications."""
    if not content:
        return

    from models.user import User as UserModel

    # GHSA-82jh-8f6p-vgx9: finditer streams matches into the dedup'd set so
    # peak memory is bounded by the number of *distinct* usernames, not the
    # number of '@' occurrences. The schema-layer max_length is the primary
    # gate; this is defense-in-depth for any future caller that bypasses it.
    usernames = _mentioned_usernames(content)
    if not usernames:
        return

    result = await db.execute(
        select(UserModel.id, UserModel.username).where(
            func.lower(UserModel.username).in_(usernames)
        )
    )
    users = result.all()

    # GHSA-m2wc-pppv-77gf: if there's an engagement context, drop recipients
    # who can't see that engagement, so @mentions can't leak engagement
    # existence / titles or be used as a username-enumeration oracle.
    if engagement_id:
        from auth.rbac import check_engagement_permission
        from models.permission import Permission
        filtered = []
        for uid, uname in users:
            try:
                if await check_engagement_permission(
                    uid, engagement_id, Permission.ENGAGEMENT_VIEW.value, db
                ):
                    filtered.append((uid, uname))
            except Exception:
                logger.warning("presence permission check failed for %s; dropping", uid, exc_info=True)
                continue  # fail closed
        users = filtered

    for uid, _uname in users:
        await create_notification(
            db=db,
            user_id=uid,
            event_type="mention",
            title=title,
            message=message,
            link=link,
            actor_id=actor_id,
            engagement_id=engagement_id,
        )


# Fields where we only note "updated" rather than dumping full old/new text
_LONG_TEXT_FIELDS = {
    "description", "content", "scope", "objectives", "notes",
    "impact", "technical_details", "steps_to_reproduce", "mitigations", "fix_verification",
    "references", "steps", "expected_result", "actual_result",
}

# Fields whose values must never appear in activity logs / reports. Sourced
# from utils.vault_crypto so anything encrypted at rest is automatically
# redacted from the diff stream — add new vault-sensitive columns there and
# this set follows.
from utils.vault_crypto import ENCRYPTED_FIELDS as _VAULT_ENCRYPTED_FIELDS
_REDACTED_FIELDS = frozenset(_VAULT_ENCRYPTED_FIELDS)


def build_change_summary(
    old_obj: Any,
    update_data: dict,
    label: str = "Updated",
) -> str:
    """Compare old object attributes against incoming update_data dict.

    Returns a human-readable string like:
        'Updated status: planning → active, name: Old Name → New Name'

    Long text fields just say 'updated <field>' to avoid overwhelming logs.
    Redacted (vault-sensitive) fields say '<field> (changed)' without values.
    Fields whose value did not actually change are omitted.
    """
    parts: list[str] = []
    for field, new_val in update_data.items():
        old_val = getattr(old_obj, field, None)
        if field in _REDACTED_FIELDS:
            # Don't render or compare values — old_val may be ciphertext and
            # new_val is plaintext input; either way, neither must reach logs.
            parts.append(f"{field.replace('_', ' ')} (changed)")
            continue
        # Skip unchanged values
        if old_val == new_val:
            continue
        if field in _LONG_TEXT_FIELDS:
            parts.append(field.replace("_", " "))
        else:
            # Format values nicely
            old_display = _fmt(old_val)
            new_display = _fmt(new_val)
            parts.append(f"{field.replace('_', ' ')}: {old_display} → {new_display}")

    if not parts:
        return f"{label} (no field changes)"
    return f"{label} — {', '.join(parts)}"


def _fmt(val: Any) -> str:
    """Format a value for display in a log message."""
    if val is None:
        return "none"
    if isinstance(val, bool):
        return str(val).lower()
    if isinstance(val, str) and len(val) > 60:
        return f"'{val[:57]}...'"
    return str(val)


def _normalize_for_match(val: Any) -> Any:
    """Coerce enum values to their underlying scalar so the changes-dict
    fallback in ``_match_condition`` lines up with the way top-level
    ``extra_context`` entries are typed today.

    Routers populating top-level keys explicitly write
    ``"severity": finding.severity.value.lower()`` — without this
    coercion, the same lookup via ``context["changes"]["severity"]["new"]``
    would return the enum object, and ``str(<Severity.CRITICAL>).lower()``
    is not ``"critical"``. Strings, numbers, bools, None, lists/dicts
    pass through unchanged.
    """
    import enum
    if isinstance(val, enum.Enum):
        return val.value
    return val


def compute_changes_dict(old_obj: Any, update_data: dict) -> dict[str, dict[str, Any]]:
    """Structured counterpart to :func:`build_change_summary`.

    Returns ``{field: {"old": old_val, "new": new_val}}`` for each
    field whose value actually changed. Vault-redacted fields appear
    as ``{"changed": True}`` without values (matches the redacted
    treatment in the prose helper).

    Consumed by ``_match_condition`` in the automation engine so that
    automation rules can fire on update events without scraping the
    prose change summary — that scrape was the unsafe regex fallback
    GHSA-88hm-p8rq-cfw2 deleted, and this dict is the structured
    replacement.

    Fields whose old/new values are equal are omitted, mirroring the
    prose helper. Enum values are coerced via ``_normalize_for_match``
    so condition lookups via the changes-fallback path produce the
    same scalar shape that callers manually pass into top-level
    ``extra_context``. Callers normally pass this dict under
    ``extra_context["changes"]`` to ``create_activity_log``.
    """
    changes: dict[str, dict[str, Any]] = {}
    for field, new_val in update_data.items():
        old_val = getattr(old_obj, field, None)
        if field in _REDACTED_FIELDS:
            # Don't leak old/new values for vault-encrypted fields (the
            # same ``_REDACTED_FIELDS`` set the prose summary uses).
            # Surface the *fact* of the change so a condition like
            # ``has password (changed)`` could still match in the future.
            changes[field] = {"changed": True}
            continue
        if old_val == new_val:
            continue
        changes[field] = {
            "old": _normalize_for_match(old_val),
            "new": _normalize_for_match(new_val),
        }
    return changes


_CRUD_VERBS = ("created", "updated", "deleted")


def plugin_event_name(resource_type: str, action: str) -> str:
    """Plugin event-bus name for an activity-log action.

    Activity actions are spelled ``created_asset`` / ``updated_finding`` etc.;
    the documented plugin hooks are ``<resource>.created`` / ``.updated`` /
    ``.deleted``, so a leading CRUD verb is normalized (``created_vault_item``
    with resource type ``vault_item`` → ``vault_item.created``). Other actions pass
    through as ``<resource>.<action>`` (e.g. ``asset.imported_assets``)."""
    for verb in _CRUD_VERBS:
        if action == verb or action.startswith(f"{verb}_"):
            return f"{resource_type}.{verb}"
    return f"{resource_type}.{action}"


# Rules run as background tasks (see create_activity_log, step 4). The test
# suite sets this True so rules run inline on the test session instead of
# opening a session on the real database.
AUTOMATION_INLINE = False
AUTOMATION_TIMEOUT_S = float(os.getenv("AUTOMATION_TIMEOUT_S", "120"))
_automation_tasks: "set[asyncio.Task]" = set()


async def _evaluate_automations(db, action, resource_type, context, extra_context) -> None:
    """Evaluate the generic trigger plus any status-change trigger, then
    commit the rules' side-effects (notifications, trigger stats)."""
    try:
        from utils.automation_engine import evaluate_rules
        await evaluate_rules(db, action, context)

        # Fire specialized status-change triggers ONLY on an actual status
        # transition. create_activity_log receives the current status in
        # extra_context for creates and non-status edits alike, so keying on
        # the mere presence of a "status" key mis-fired *_status_changed on
        # finding CREATE (a brand-new open/medium finding matched a "when
        # marked Verified" rule) and on every finding edit that never touched
        # status. compute_changes_dict records real transitions under
        # extra_context["changes"]["status"] = {"old", "new"} and omits
        # unchanged fields — gate on that instead.
        changes = (extra_context or {}).get("changes") or {}

        # A catalog trigger that isn't an action name of its own: executing
        # a test case is logged as a test case update.
        derived = []
        executed = changes.get("is_executed")
        if (resource_type == "testcase" and isinstance(executed, dict)
                and executed.get("new") is True and not executed.get("old")):
            derived.append("executed_testcase")
        # Marking a domain / server burned is an update that moved status to BURNED.
        infra_status = changes.get("status")
        if isinstance(infra_status, dict) and infra_status.get("new") == "BURNED":
            burned_trigger = {"infra_domain": "domain_burned", "infra_item": "server_burned"}.get(resource_type)
            if burned_trigger:
                derived.append(burned_trigger)
        for trigger in derived:
            await evaluate_rules(db, trigger, context)

        if isinstance(changes.get("status"), dict):
            status_trigger = {
                "finding": "finding_status_changed",
                "engagement": "engagement_status_changed",
                "cleanup_artifact": "cleanup_status_changed",
            }.get(resource_type)
            if status_trigger:
                await evaluate_rules(db, status_trigger, context)

        await db.commit()
    except Exception as e:
        logger.warning("[ActivityLog] Automation engine error (non-fatal): %s", e, exc_info=True)
        try:
            await db.rollback()
        except Exception:  # silent: rollback after a failure already being handled
            pass


async def _run_automations_background(action, resource_type, context, extra_context) -> None:
    import database
    try:
        async with database.AsyncSessionLocal() as adb:
            await asyncio.wait_for(
                _evaluate_automations(adb, action, resource_type, context, extra_context),
                AUTOMATION_TIMEOUT_S,
            )
    except asyncio.TimeoutError:
        logger.warning("[ActivityLog] Automations for %r on %s %s timed out after %ss",
                       action, resource_type, context.get("resource_id"), AUTOMATION_TIMEOUT_S)
    except Exception as e:
        logger.warning(f"[ActivityLog] Background automation error: {e}")


async def drain_automations(timeout: float | None = None) -> None:
    """Wait for in-flight background automations (tests; graceful shutdown)."""
    if _automation_tasks:
        await asyncio.wait(set(_automation_tasks), timeout=timeout)


async def create_activity_log(
    db: AsyncSession,
    engagement_id: str,
    user_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    resource_name: Optional[str] = None,
    details: Optional[str] = None,
    extra_context: dict = None,
    origin_engagement_id: Optional[str] = None,
):
    """Record an audit entry, then broadcast it and run plugins/automations.
    Non-fatal: never raises.

    Call it AFTER the change it describes is committed. It commits only its
    own entry: the insert runs in a SAVEPOINT, so a failed log rolls back
    the log alone. It used to commit (or, on failure, roll back) whatever
    the caller had pending: logging before a delete committed half of a
    cascade, and recorded deletes that then failed.

    If the session still holds uncommitted ORM changes the entry is left
    for the caller's own commit, so the two land (or fail) together, and a
    warning names the call site. tests/test_activity_log_call_sites.py
    keeps call sites in the commit-first order.

    ``origin_engagement_id`` is for an entry about an engagement that no
    longer exists (its deletion), where ``engagement_id`` can't be set.
    """
    import enum

    # A str-Enum member (ResourceType.THREAD) formats as "ResourceType.THREAD",
    # which named plugin events "ResourceType.THREAD.created". Use its value.
    if isinstance(resource_type, enum.Enum):
        resource_type = resource_type.value

    # ── 1. Persist the activity log entry ──────────────────────────────
    caller_pending = bool(db.new or db.dirty or db.deleted)
    try:
        log_entry = ActivityLog(
            engagement_id=engagement_id,
            origin_engagement_id=origin_engagement_id,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            resource_name=resource_name,
            details=details
        )
        async with db.begin_nested():
            db.add(log_entry)
        if caller_pending:
            logger.warning(
                "create_activity_log(%s %s) called with uncommitted changes; "
                "the entry is left for the caller's commit", action, resource_type,
                stack_info=True,
            )
        else:
            await db.commit()
    except Exception as e:
        logger.warning("create_activity_log: failed to persist log entry: %s", e, exc_info=True)
        # A failed savepoint has already undone itself. A failed commit
        # leaves the session needing a rollback; only the entry is lost,
        # since the commit path runs only with nothing else pending.
        if not caller_pending:
            try:
                await db.rollback()
            except Exception:  # silent: rollback after a failure already being handled
                pass
        return  # Don't run side-effects if we can't even log

    # ── 2. WebSocket broadcasts ────────────────────────────────────────
    # Only engagement events go out live. With no engagement there is
    # nothing to gate recipients on, and dashboard:global would hand an
    # account-security or admin-settings event (recovery codes used, stats
    # scope changed, …) to every logged-in user. Those stay in the audit log.
    if engagement_id:
        try:
            # Says only what changed, not its name or details: clients use it
            # to refetch, and the refetch applies each type's *_view. The
            # channels admit anyone who can view the engagement, and the
            # name / details of a vault item or finding are that record's
            # data (the activity feed filters them per type too).
            event_payload = {
                "type": "activity_log",
                "action": action,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "user_id": user_id,
                "engagement_id": engagement_id,
            }
            await manager.broadcast_to_resource("engagement", engagement_id, event_payload)
            # dashboard:global is open to any authenticated subscriber, so pass
            # db down — broadcast_to_resource will filter recipients by
            # ENGAGEMENT_VIEW membership against this event's engagement_id.
            await manager.broadcast_to_resource("dashboard", "global", event_payload, db=db)
            await manager.broadcast_to_resource("dashboard", engagement_id, event_payload)
        except Exception as e:
            logger.warning(f"[ActivityLog] Broadcast error (non-fatal): {e}")

    # ── 3. Plugin event bus ────────────────────────────────────────────
    try:
        from utils.event_bus import event_bus
        await event_bus.emit(plugin_event_name(resource_type, action), {
            "resource_id": resource_id,
            "resource_name": resource_name,
            "resource_type": resource_type,
            "action": action,
            "engagement_id": engagement_id,
            "user_id": user_id,
            "details": details,
        })
    except Exception as e:
        logger.warning(f"[ActivityLog] EventBus emit error (non-fatal): {e}")

    # ── 4. Automation engine ───────────────────────────────────────────
    context = {
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "resource_name": resource_name,
        "engagement_id": engagement_id,
        "user_id": user_id,
        "details": details,
    }
    if extra_context:
        context.update(extra_context)
    if AUTOMATION_INLINE:
        await _evaluate_automations(db, action, resource_type, context, extra_context)
    else:
        # Off the request path: rule actions send webhooks (10s timeout) and
        # email, and ran inside the triggering request — on its session, so
        # their commit also committed whatever else the caller had pending.
        # The triggering change is already committed above (step 1), so a
        # fresh session sees it.
        from utils.tasks import spawn
        spawn(_run_automations_background(action, resource_type, context, extra_context),
              name=f"automations:{action}", group=_automation_tasks)

def _presence_free(resource_type: str, resource_id: str) -> bool:
    """Channels nobody shows presence for: ``dashboard:global`` (every signed-in
    tab) and ``user:<id>`` (one user's own tabs). Presence there was pure cost —
    each join, identify and leave sent the full online-user list, photos
    included, to every subscriber — and it showed everyone who was online."""
    return resource_type == "user" or (resource_type == "dashboard" and resource_id == "global")


class ConnectionManager:
    def __init__(self):
        # Store active connections: resource_type -> resource_id -> list of websockets
        self.active_connections: Dict[str, Dict[str, List[WebSocket]]] = {}
        # Store active users info: websocket -> user_info
        self.connection_info: Dict[WebSocket, dict] = {}
        # websocket -> stable id for its entries in the cross-worker presence
        # registry (utils/ws_bus.py)
        self.connection_ids: Dict[WebSocket, str] = {}

    async def connect(self, websocket: WebSocket, resource_type: str, resource_id: str, user_info: dict):
        if resource_type not in self.active_connections:
            self.active_connections[resource_type] = {}
        
        if resource_id not in self.active_connections[resource_type]:
            self.active_connections[resource_type][resource_id] = []
        
        # Just add the new connection — old stale connections from the same user
        # are pruned naturally when broadcast fails (in broadcast_to_resource).
        # DO NOT close existing connections here: the close event triggers the
        # client to reconnect, which closes THIS connection, creating an
        # infinite disconnect/reconnect loop.
        self.active_connections[resource_type][resource_id].append(websocket)
        self.connection_info[websocket] = user_info
        conn_id = self.connection_ids.setdefault(websocket, uuid.uuid4().hex)
        if _presence_free(resource_type, resource_id):
            return
        from utils.ws_bus import bus
        await bus.presence_add(resource_type, resource_id, conn_id, user_info)

        # Broadcast user joined
        await self.broadcast_to_resource(resource_type, resource_id, {
            "type": "presence_update",
            "action": "joined",
            "user": user_info
        })

    def disconnect(self, websocket: WebSocket, resource_type: str, resource_id: str):
        if resource_type in self.active_connections:
            if resource_id in self.active_connections[resource_type]:
                if websocket in self.active_connections[resource_type][resource_id]:
                    self.active_connections[resource_type][resource_id].remove(websocket)

                    # Clean up empty lists
                    if not self.active_connections[resource_type][resource_id]:
                        del self.active_connections[resource_type][resource_id]

        user_info = self.connection_info.pop(websocket, None)
        conn_id = self.connection_ids.pop(websocket, None)
        if conn_id:
            self._spawn_presence_remove([(resource_type, resource_id)], conn_id)

        # We can't await here directly if called from a non-async context,
        # but in FastAPI disconnects are typically handled in the endpoint loop.
        return user_info

    async def refresh_presence(self, websocket: WebSocket, resource_type: str, resource_id: str):
        """Re-publish this connection's (updated) user info to the cross-worker
        presence registry, which ``active_users`` is read from."""
        conn_id = self.connection_ids.get(websocket)
        info = self.connection_info.get(websocket)
        if conn_id and info is not None and not _presence_free(resource_type, resource_id):
            from utils.ws_bus import bus
            await bus.presence_add(resource_type, resource_id, conn_id, info)

    async def leave(self, websocket: WebSocket, resource_type: str, resource_id: str):
        """Async disconnect: removes the cross-worker presence entry before
        returning, so a following "left" broadcast lists the right users."""
        conn_id = self.connection_ids.get(websocket)
        if conn_id:
            from utils.ws_bus import bus
            await bus.presence_remove(resource_type, resource_id, conn_id)
        return self.disconnect(websocket, resource_type, resource_id)

    @staticmethod
    def _spawn_presence_remove(channels, conn_id: str) -> None:
        from utils.ws_bus import bus
        if not bus.active:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        for r_type, r_id in channels:
            _spawn(loop, bus.presence_remove(r_type, r_id, conn_id))

    def _purge_socket_everywhere(self, websocket: WebSocket) -> None:
        """Drop ``websocket`` from every channel it's registered in and from
        ``connection_info``. Used by ``broadcast_to_resource`` when a send
        fails: a socket dead on one channel is dead on all of them, but
        before this helper the cleanup was per-channel and the same dead
        socket would linger in any other channel it was subscribed to
        until that channel's next broadcast. The lingering entries were
        the leak the GHSA-c96m-c63f-3f2c follow-up flagged.
        """
        removed = []
        for r_type, channels in list(self.active_connections.items()):
            for r_id, sockets in list(channels.items()):
                if websocket in sockets:
                    sockets.remove(websocket)
                    removed.append((r_type, r_id))
                    if not sockets:
                        del channels[r_id]
            if not channels:
                del self.active_connections[r_type]
        self.connection_info.pop(websocket, None)
        conn_id = self.connection_ids.pop(websocket, None)
        if conn_id:
            self._spawn_presence_remove(removed, conn_id)

    async def broadcast_to_resource(
        self,
        resource_type: str,
        resource_id: str,
        message: dict,
        db: Optional[AsyncSession] = None,
    ):
        # Fail-closed guard on the cross-engagement notification channel.
        # ``dashboard:global`` runs the per-recipient engagement-membership
        # filter only when the message carries an ``engagement_id``
        # (see ``gating_engagement`` below). Messages without one
        # (presence_update from ``connect()``, chat-platform-level
        # broadcasts) are intentionally fanned out to every subscriber
        # and don't need ``db``. The guard mirrors that condition:
        # raise only when filtering would have run and can't.
        #
        # ``create_activity_log`` is the only caller that ships
        # engagement-scoped events on this channel today and supplies
        # ``db``, so this guard only fires when a future caller of that
        # shape forgets the kwarg. GHSA-pqj4-49q4-rw4f follow-up.
        if (
            resource_type == "dashboard"
            and resource_id == "global"
            and message.get("engagement_id")
            and db is None
        ):
            raise ValueError(
                "broadcast_to_resource('dashboard', 'global', ...) with an "
                "engagement_id requires a db session for the per-recipient "
                "engagement-membership filter; refusing to broadcast unfiltered."
            )

        from utils.ws_bus import bus

        if message.get("type") in ("presence_update", "cursor_update") and _presence_free(resource_type, resource_id):
            return
        if message.get("type") == "presence_update":
            # Users on this channel across every worker (Redis registry), or
            # just this worker's sockets when the registry is unavailable.
            infos = await bus.presence_list(resource_type, resource_id)
            if infos is None:
                infos = [
                    self.connection_info.get(ws)
                    for ws in self.active_connections.get(resource_type, {}).get(resource_id, [])
                ]
            # Deduplicate by user ID (a user may have multiple connections)
            seen_ids = set()
            active_users = []
            for info in infos:
                if info and info.get('id') not in seen_ids:
                    seen_ids.add(info['id'])
                    active_users.append(info)
            # Sort by user ID for stable ordering (prevents icon flipping)
            active_users.sort(key=lambda u: u.get('id', ''))
            message["active_users"] = active_users

        await self._deliver_local(resource_type, resource_id, message, db)
        await bus.publish("resource", {"rt": resource_type, "rid": resource_id, "m": message})

    async def _deliver_from_bus(self, payload: dict) -> None:
        """Another worker's broadcast: deliver to this worker's sockets. The
        dashboard:global membership gate runs here, per recipient, with a
        session of our own (the origin's session doesn't cross processes)."""
        resource_type, resource_id, message = payload.get("rt"), payload.get("rid"), payload.get("m")
        if not resource_type or not resource_id or not isinstance(message, dict):
            return
        if resource_id not in self.active_connections.get(resource_type, {}):
            return
        if resource_type == "dashboard" and resource_id == "global" and message.get("engagement_id"):
            from database import AsyncSessionLocal
            async with AsyncSessionLocal() as db:
                await self._deliver_local(resource_type, resource_id, message, db)
        else:
            await self._deliver_local(resource_type, resource_id, message, None)

    async def _deliver_local(
        self,
        resource_type: str,
        resource_id: str,
        message: dict,
        db: Optional[AsyncSession],
    ) -> None:
        if resource_type in self.active_connections:
            if resource_id in self.active_connections[resource_type]:
                # dashboard:global is the cross-engagement notification stream.
                # Subscribers are any authenticated user; the membership gate
                # has to be applied per-recipient at broadcast time so a
                # subscriber only receives events for engagements they can see.
                # Other channels (engagement:X, dashboard:X, note:X) are scoped
                # at subscribe time and need no per-recipient filter.
                gating_engagement: Optional[str] = None
                if (
                    resource_type == "dashboard"
                    and resource_id == "global"
                    and db is not None
                ):
                    gating_engagement = message.get("engagement_id")

                encoded_message = json.dumps(message)
                recipients = []
                # Snapshot before iteration: the gating filter is async and
                # other tasks may mutate `self.active_connections` while we
                # await; iterating a list copy keeps the loop deterministic.
                for connection in list(self.active_connections[resource_type][resource_id]):
                    if gating_engagement is not None:
                        info = self.connection_info.get(connection) or {}
                        recipient_id = info.get("id")
                        if not recipient_id:
                            # Fail closed: don't deliver to unidentified connections
                            continue
                        try:
                            # Same audience as the engagement itself: admin
                            # roles and VIEW_ALL_ENGAGEMENTS holders get every
                            # engagement's events, others need ENGAGEMENT_VIEW.
                            from auth.rbac import can_view_engagement
                            allowed = await can_view_engagement(
                                recipient_id, gating_engagement, db,
                            )
                        except Exception as e:
                            logger.warning(
                                f"dashboard:global membership check failed for "
                                f"user {recipient_id} on engagement "
                                f"{gating_engagement}: {e}"
                            )
                            allowed = False
                        if not allowed:
                            continue
                    recipients.append(connection)

                # Send to everyone at once, each bounded by _SEND_TIMEOUT_S.
                # Sequential awaits let one client that stopped reading (full
                # TCP buffer) stall every recipient after it, the request that
                # triggered the broadcast and, via the bus, the worker's
                # delivery of every other worker's events.
                results = await asyncio.gather(
                    *(asyncio.wait_for(c.send_text(encoded_message), _SEND_TIMEOUT_S) for c in recipients),
                    return_exceptions=True,
                )
                for conn, result in zip(recipients, results):
                    if not isinstance(result, BaseException):
                        continue
                    # Send failed or timed out → treat the socket as dead on
                    # every channel it's registered in, not just this one
                    # (GHSA-c96m-c63f-3f2c follow-up). A slow one is closed so
                    # its client reconnects instead of silently missing events.
                    self._purge_socket_everywhere(conn)
                    if isinstance(result, asyncio.TimeoutError):
                        logger.info("ws: dropping a socket that didn't accept a send within %ss", _SEND_TIMEOUT_S)
                        _spawn_close(conn)

manager = ConnectionManager()


async def broadcast_live(resource_type: str, resource_id: str, event_type: str, actor=None, /, **fields) -> None:
    """A live "something changed" nudge on a WebSocket channel. Best effort:
    never raises, since the change it describes is already committed.

    Every event is ``{"type": event_type, "actor_id", "actor_username",
    **fields}``. ``event_type`` is ``<thing>_<past tense>`` (``note_created``,
    ``discussion_updated``); ``actor`` is the acting ``User`` or its id (None
    for the system), so a client can skip its own echo or name who did it."""
    payload = {"type": event_type,
               "actor_id": actor if isinstance(actor, str) else getattr(actor, "id", None),
               "actor_username": getattr(actor, "username", None),
               **fields}
    try:
        await manager.broadcast_to_resource(resource_type, resource_id, payload)
    except Exception:  # noqa: BLE001
        logger.warning("Live %s broadcast failed", event_type, exc_info=True)


def _spawn_close(websocket) -> None:
    """Close a stalled socket in the background (the close frame can block
    on the same full buffer), bounded so the task can't linger."""
    async def _close():
        try:
            await asyncio.wait_for(websocket.close(code=1013), _SEND_TIMEOUT_S)
        except BaseException:  # silent: closing a stalled socket, best effort (incl. cancel)
            pass
    from utils.tasks import spawn
    spawn(_close(), name="ws-close")


async def _republish_local_presence() -> None:
    """Publish every local connection's presence — for when the bus comes up
    after sockets were already accepted (Redis was down at worker start)."""
    from utils.ws_bus import bus
    for resource_type, by_id in list(manager.active_connections.items()):
        for resource_id, sockets in list(by_id.items()):
            for ws in list(sockets):
                conn_id = manager.connection_ids.get(ws)
                info = manager.connection_info.get(ws)
                if conn_id and info is not None:
                    await bus.presence_add(resource_type, resource_id, conn_id, info)


def _register_bus_handlers() -> None:
    from utils.ws_bus import bus
    bus.register("resource", manager._deliver_from_bus)
    bus.on_activate(_republish_local_presence)


_register_bus_handlers()
