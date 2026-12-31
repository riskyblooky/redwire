"""Automation rule evaluation engine.

Called from create_activity_log after every event.  Loads all enabled rules
matching the trigger_type, evaluates conditions against the event context,
and executes matched actions.
"""

import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import quote as _url_quote
from xml.sax.saxutils import escape as _xml_escape

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from utils.ssrf import validate_outbound_url, OutboundURLError

logger = logging.getLogger(__name__)

# Headers stripped from caller-supplied webhook actions so the request can't
# carry attacker-chosen credentials or spoof its origin (GHSA-7f74-569m-w73h).
_BLOCKED_WEBHOOK_HEADERS = {
    "authorization", "proxy-authorization", "cookie", "host",
    "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip",
}


# Receiver-rendered chat-platform tokens — neutralised inside JSON-body
# webhook substitutions. GHSA-rvcc follow-up: the original fix closed the
# *structural* breakout primitive (escape `"` so a substituted value can't
# inject sibling JSON keys), but tokens like Slack `<!channel>` and
# `<https://x|click>` are valid JSON string content and survive any JSON
# escape — once delivered, the receiver renders the broadcast / phishing
# hyperlink under the platform integration's identity. Defang is
# conservative: replace the rendering token with a readable literal so
# the textual signal is preserved, only the side effect is removed.
_SLACK_BROADCAST_RE = re.compile(r"<!(channel|here|everyone)>", re.IGNORECASE)
_SLACK_USER_RE = re.compile(r"<@[UW][A-Z0-9]+(?:\|[^>]*)?>")
_SLACK_GROUP_RE = re.compile(r"<!subteam\^[A-Z0-9]+(?:\|([^>]*))?>", re.IGNORECASE)
_SLACK_CHANNEL_RE = re.compile(r"<#[CG][A-Z0-9]+(?:\|([^>]*))?>")
_MRKDWN_LINK_RE = re.compile(r"<(https?://[^|>\s]+)\|([^>]*)>")
_TEAMS_AT_RE = re.compile(r"<at(?:\s+id=\"[^\"]*\")?\s*>([^<]*)</at>", re.IGNORECASE)


def _defang_chat_tokens(val: str) -> str:
    """Neutralise receiver-rendered chat-platform tokens in ``val``.

    Applied before JSON-escaping in :func:`_escape_template_value` so a
    low-privileged user-authored string (finding title, asset name, etc.)
    can't smuggle Slack broadcasts (`<!channel>`), `@user` pings,
    Teams `<at>` mentions, or `<url|text>` hyperlinks past the webhook
    boundary. Defangs in place rather than rejecting so legitimate
    content reads naturally to the recipient.
    """
    if not val or "<" not in val:
        return val
    val = _SLACK_BROADCAST_RE.sub(lambda m: f"[@{m.group(1).lower()}]", val)
    val = _SLACK_USER_RE.sub("[user mention]", val)
    val = _SLACK_GROUP_RE.sub(
        lambda m: f"[group mention: {m.group(1)}]" if m.group(1) else "[group mention]", val
    )
    val = _SLACK_CHANNEL_RE.sub(
        lambda m: f"[channel mention: {m.group(1)}]" if m.group(1) else "[channel mention]", val
    )
    val = _MRKDWN_LINK_RE.sub(lambda m: f"{m.group(2)} ({m.group(1)})", val)
    val = _TEAMS_AT_RE.sub(
        lambda m: f"[mention: {m.group(1).strip()}]" if m.group(1).strip() else "[mention]", val
    )
    return val


def _escape_template_value(val: str, content_type: Optional[str]) -> str:
    """Escape ``val`` for substitution into a webhook body of the given content type.

    Used by :func:`_execute_webhook` to keep low-privileged user input
    (finding/asset/discussion titles, etc.) from breaking out of the
    string position the admin's template placed it in
    (GHSA-rvcc-9pr2-v23q). JSON-body callsites additionally run the value
    through :func:`_defang_chat_tokens` so receiver-rendered Slack/Teams
    tokens can't ride a substituted string into a chat-platform broadcast.
    """
    ct = (content_type or "").lower().split(";", 1)[0].strip()
    if ct == "application/json" or ct.endswith("+json"):
        # json.dumps wraps in quotes; strip them so the admin's surrounding
        # "…" in the template is preserved.
        return json.dumps(_defang_chat_tokens(val))[1:-1]
    if ct in ("application/xml", "text/xml") or ct.endswith("+xml"):
        return _xml_escape(val, {'"': "&quot;", "'": "&apos;"})
    if ct == "application/x-www-form-urlencoded":
        return _url_quote(val, safe="")
    return val


def _looks_like_json_template(template: str, placeholders: List[str]) -> bool:
    """True if the template parses as JSON when each ``{{key}}`` is replaced
    by a JSON-value sentinel — i.e., the admin authored a JSON body.

    Uses ``0`` as the sentinel so it's valid both as a bare value
    (``{"count":0}``) and inside a quoted string (``{"text":"0"}``).
    Requires the template to begin with ``{`` or ``[`` so a bare
    ``{{name}}`` template isn't mis-classified as JSON.
    """
    probe = template
    for key in placeholders:
        probe = probe.replace(f"{{{{{key}}}}}", "0")
    stripped = probe.lstrip()
    if not stripped or stripped[0] not in "{[":
        return False
    try:
        json.loads(probe)
        return True
    except ValueError:
        return False


# ── condition evaluation ──────────────────────────────────────────────

def _to_float(val: Any) -> Optional[float]:
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _expected_to_list(expected: Any) -> List[str]:
    """Normalize an expected condition value into a list of lowercased strings.

    Accepts an actual list, or a comma-separated string.
    """
    if isinstance(expected, (list, tuple, set)):
        return [str(v).strip().lower() for v in expected if str(v).strip()]
    if expected is None:
        return []
    return [v.strip().lower() for v in str(expected).split(",") if v.strip()]


def _match_condition(condition: dict, context: Dict[str, Any]) -> bool:
    """Evaluate a single condition against the event context.

    Supports scalar operators (equals/not_equals/contains/in) and numeric
    operators (gt/gte/lt/lte) for things like cvss_score. List-typed
    actuals (e.g. tags = ["critical","sqli"]) get the multi-value
    operators has_any/has_all/has_none, plus sensible fallbacks for the
    scalar operators.
    """
    field = condition.get("field", "")
    operator = condition.get("operator", "equals")
    expected = condition.get("value", "")

    actual = context.get(field)

    if actual is None:
        # GHSA-88hm-p8rq-cfw2 follow-up: structured fallback when the
        # post-update value isn't a top-level context key. ``compute_changes_dict``
        # puts {field: {"old": …, "new": …}} under ``context["changes"]``;
        # consult it before giving up. Restores the update-event matching
        # capability that the deleted prose-regex fallback was trying to
        # provide, without ever parsing an attacker-influenced string.
        changes = context.get("changes") or {}
        if field in changes and isinstance(changes[field], dict):
            actual = changes[field].get("new")

    if actual is None:
        logger.debug(f"  [AUTOMATION] Condition '{field} {operator} {expected}' → field not found in context")
        return False

    # ── numeric operators ──────────────────────────────────────────────
    if operator in ("gt", "gte", "lt", "lte"):
        a_num = _to_float(actual)
        e_num = _to_float(expected)
        if a_num is None or e_num is None:
            result = False
        elif operator == "gt":
            result = a_num > e_num
        elif operator == "gte":
            result = a_num >= e_num
        elif operator == "lt":
            result = a_num < e_num
        else:  # lte
            result = a_num <= e_num
        logger.debug(f"  [AUTOMATION] Condition '{field} {operator} {expected}' → actual={actual} → {'MATCH' if result else 'NO MATCH'}")
        return result

    # ── list-typed actual (e.g. tags) ──────────────────────────────────
    if isinstance(actual, (list, tuple, set)):
        actual_list = [str(v).lower() for v in actual]
        expected_list = _expected_to_list(expected)
        if operator == "has_any" or operator == "in":
            result = any(e in actual_list for e in expected_list)
        elif operator == "has_all":
            result = all(e in actual_list for e in expected_list) if expected_list else True
        elif operator == "has_none" or operator == "not_equals":
            result = not any(e in actual_list for e in expected_list)
        elif operator == "equals":
            # equals on a list = the single expected value is present
            single = (expected_list[0] if expected_list else "")
            result = single in actual_list
        elif operator == "contains":
            # contains: substring match against any element
            result = any(str(expected).lower() in v for v in actual_list)
        else:
            result = False
        logger.debug(f"  [AUTOMATION] Condition '{field} {operator} {expected}' → actual={actual_list} → {'MATCH' if result else 'NO MATCH'}")
        return result

    # ── scalar string ops ──────────────────────────────────────────────
    actual_str = str(actual).lower()
    expected_str = str(expected).lower()

    if operator == "equals":
        result = actual_str == expected_str
    elif operator == "not_equals":
        result = actual_str != expected_str
    elif operator == "contains":
        result = expected_str in actual_str
    elif operator == "in":
        values = [v.strip().lower() for v in expected_str.split(",")]
        result = actual_str in values
    elif operator == "has_any":
        values = [v.strip().lower() for v in expected_str.split(",")]
        result = actual_str in values
    elif operator == "has_none":
        values = [v.strip().lower() for v in expected_str.split(",")]
        result = actual_str not in values
    else:
        result = False

    logger.debug(f"  [AUTOMATION] Condition '{field} {operator} {expected}' → actual='{actual_str}' expected='{expected_str}' → {'MATCH' if result else 'NO MATCH'}")
    return result


def _all_conditions_match(conditions: List[dict], context: Dict[str, Any]) -> bool:
    """All conditions must match (AND logic)."""
    if not conditions:
        return True  # No conditions = always match
    return all(_match_condition(c, context) for c in conditions)



def _condition_actual(field: str, context: Dict[str, Any]) -> Any:
    """The value _match_condition tests for ``field``: the top-level key, or
    the post-update value under ``changes``."""
    actual = context.get(field)
    if actual is None:
        changes = context.get("changes") or {}
        if field in changes and isinstance(changes[field], dict):
            actual = changes[field].get("new")
    return actual


# ── action outcomes ───────────────────────────────────────────────────
# Every executor returns {"status": SUCCESS|FAILED|SKIPPED, "detail": str}.
# The detail lands in the run log (automation_runs), so it carries counts,
# HTTP status codes and error text, never a webhook URL path, header or body.

_DETAIL_MAX = 300


def _outcome(status: str, detail: str) -> Dict[str, str]:
    return {"status": status, "detail": (detail or "")[:_DETAIL_MAX]}


def _ok(detail: str) -> Dict[str, str]:
    return _outcome("SUCCESS", detail)


def _failed(detail: str) -> Dict[str, str]:
    return _outcome("FAILED", detail)


def _skipped(detail: str) -> Dict[str, str]:
    return _outcome("SKIPPED", detail)


def _scrub_secret_text(text: str, url: Optional[str]) -> str:
    """Remove a webhook URL (and its path / query, which hold the receiver's
    token) from an error message before it is stored or logged."""
    from urllib.parse import urlsplit
    from utils.automation_secrets import MASK, mask_url
    if not url:
        return text
    text = text.replace(url, mask_url(url) or MASK)
    try:
        parts = urlsplit(url)
    except ValueError:
        return text
    for piece in (parts.path + (f"?{parts.query}" if parts.query else ""), parts.path, parts.query,
                  parts.netloc if "@" in parts.netloc else ""):
        if piece and len(piece) > 1:
            text = text.replace(piece, MASK)
    return text


def _error_detail(exc: BaseException, url: Optional[str] = None) -> str:
    msg = str(exc).strip()
    text = f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__
    return _scrub_secret_text(text, url)[:_DETAIL_MAX]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


# ── action executors ──────────────────────────────────────────────────

def _build_resource_link(context: Dict[str, Any]) -> Optional[str]:
    """Build a deep link to the specific resource from automation context."""
    from utils.deep_links import resource_link
    return resource_link(context.get("resource_type"), context.get("resource_id"), context.get("engagement_id"))


def _notification_link(context: Dict[str, Any]) -> Optional[str]:
    return context.get("link") or _build_resource_link(context)


async def _notify_users_recipients(db: AsyncSession, action: dict, context: Dict[str, Any],
                                   rule_name: str) -> tuple[list[str], int]:
    """The rule's named users who would get the notification: active, and
    able to see the event's engagement. Returns (recipients, skipped count)."""
    from models.user import User

    user_ids = action.get("user_ids", []) or []
    # A rule can name a user deleted since it was written. Their
    # notification row would fail the foreign key at the caller's commit
    # and roll back every notification for the event, so recipients are
    # resolved up front and unknown / deactivated ones skipped.
    ids = [u for u in user_ids if isinstance(u, str)]
    live = set((await db.execute(
        select(User.id).where(User.id.in_(ids), User.is_active == True)  # noqa: E712
    )).scalars().all()) if ids else set()
    out: list[str] = []
    for uid in user_ids:
        if uid not in live:
            logger.info("Automation %r: skipping unknown or inactive recipient %r", rule_name, uid)
            continue
        if not await _recipient_can_see_engagement(db, uid, context.get("engagement_id")):
            continue
        out.append(uid)
    return out, len(user_ids) - len(out)


async def _execute_notify_users(
    db: AsyncSession, action: dict, context: Dict[str, Any], rule_name: str,
    *,
    rule_is_personal: bool = False,
):
    """Send in-app notification to specific users.

    GHSA-jvcx-44v2-gc9m: intersect recipients with users who can see the
    event's engagement. Applies to both scoped and global rules so a global
    rule (admin-curated) can't notify users about engagements they wouldn't
    otherwise see. Fail closed on the check.
    """
    from utils.collaboration import create_notification

    message = action.get("message", f"Automation '{rule_name}' triggered")
    link = _notification_link(context)
    recipients, skipped = await _notify_users_recipients(db, action, context, rule_name)
    if not recipients:
        return _skipped(f"no eligible recipients ({skipped} skipped)" if skipped else "no recipients")
    # Bypass the default "don't ping the actor about their own
    # action" self-suppression in two cases:
    #   1. Personal rules — always owner→self; the check would
    #      silently drop every fire.
    #   2. Manual runs via the /run endpoint — the whole point of
    #      Run is to test the rule, so an admin who's also a
    #      recipient wants to actually see the notification pop.
    # For real trigger events on org rules, the default holds:
    # the rule author doesn't get pinged about their own action.
    # The per-event mute preference is honored regardless.
    is_manual = context.get("action") == "manual"
    for uid in recipients:
        await create_notification(
            db=db,
            user_id=uid,
            event_type="automation",
            title=f"⚡ {rule_name}",
            message=message,
            link=link,
            actor_id=context.get("user_id"),
            engagement_id=context.get("engagement_id"),
            skip_self_check=rule_is_personal or is_manual,
        )
    detail = f"notified {_plural(len(recipients), 'recipient')}"
    return _ok(detail + (f", {skipped} skipped" if skipped else ""))


async def _recipient_can_see_engagement(db: AsyncSession, uid: str, engagement_id) -> bool:
    """Mirror the read-side gate before notifying someone about an
    engagement event: admin/lead bypass, VIEW_ALL_ENGAGEMENTS bypass,
    otherwise engagement_view on this engagement. No engagement → no gate."""
    from auth.rbac import has_engagement_perm
    from models.permission import Permission
    from models.user import User
    if not engagement_id:
        return True
    try:
        user = (await db.execute(select(User).where(User.id == uid))).scalar_one_or_none()
        if user is None:
            return False
        # Role bypass, the view-all tier, or engagement_view on the engagement.
        return await has_engagement_perm(user, engagement_id, Permission.ENGAGEMENT_VIEW, db)
    except Exception:
        logger.warning("automation recipient check failed; skipping recipient", exc_info=True)
        return False  # fail closed


def _action_role(action: dict) -> str:
    role = action.get("role", "admin")
    # The editor used to offer "viewer", which is no role; rules saved with it
    # meant the read-only accounts.
    return "read_only" if role == "viewer" else role


async def _role_recipients(db: AsyncSession, action: dict, context: Dict[str, Any]) -> tuple[list[str], int]:
    """Active users with the action's role who can see the event's
    engagement. Returns (recipients, skipped count)."""
    from models.user import User
    result = await db.execute(
        select(User.id).where(User.role == _action_role(action), User.is_active == True)  # noqa: E712
    )
    user_ids = [r[0] for r in result.all()]
    out = []
    for uid in user_ids:
        # Same visibility gate as notify_user: a role-wide fire must not tell
        # members of that role about an engagement they can't see.
        if await _recipient_can_see_engagement(db, uid, context.get("engagement_id")):
            out.append(uid)
    return out, len(user_ids) - len(out)


async def _execute_notify_role(
    db: AsyncSession, action: dict, context: Dict[str, Any], rule_name: str
):
    """Send notification to all users with a given role."""
    from utils.collaboration import create_notification

    message = action.get("message", f"Automation '{rule_name}' triggered")
    link = _notification_link(context)
    recipients, skipped = await _role_recipients(db, action, context)
    if not recipients:
        return _skipped(f"no eligible users with role {_action_role(action)!r}")
    for uid in recipients:
        await create_notification(
            db=db,
            user_id=uid,
            event_type="automation",
            title=f"⚡ {rule_name}",
            message=message,
            link=link,
            actor_id=context.get("user_id"),
            engagement_id=context.get("engagement_id"),
        )
    detail = f"notified {_plural(len(recipients), 'recipient')}"
    return _ok(detail + (f", {skipped} skipped" if skipped else ""))


def _render_webhook(action: dict, context: Dict[str, Any], rule_name: str) -> Dict[str, Any]:
    """The request a webhook action sends: method, headers (blocked ones
    dropped) and the rendered body."""
    method = (action.get("method") or "POST").upper()
    # Drop caller-controlled headers that would let the webhook carry
    # credentials or spoof its origin against an internal service.
    headers = {
        k: v for k, v in (action.get("headers") or {}).items()
        if k.lower() not in _BLOCKED_WEBHOOK_HEADERS
    }
    body_template = action.get("body_template", "") or ""

    # Content-type-aware template substitution. The canonical use of this
    # feature is a Slack/Teams/Discord/Jira JSON webhook; an Operator-supplied
    # {{resource_name}} carrying " or \ would otherwise break out of the
    # admin's quoted string and inject sibling keys (GHSA-rvcc-9pr2-v23q).
    content_type = next(
        (v for k, v in headers.items() if k.lower() == "content-type"),
        None,
    )
    if not content_type and _looks_like_json_template(body_template, list(context.keys())):
        content_type = "application/json"

    body = body_template
    for key, val in context.items():
        placeholder = f"{{{{{key}}}}}"
        safe_val = _escape_template_value(str(val) if val is not None else "", content_type)
        body = body.replace(placeholder, safe_val)

    # If no template, send context as JSON
    if not body_template:
        body = json.dumps({
            "rule": rule_name,
            "trigger": context.get("action"),
            "resource_type": context.get("resource_type"),
            "resource_name": context.get("resource_name"),
            "engagement_id": context.get("engagement_id"),
            "details": context.get("details"),
        }, default=str)
        if "Content-Type" not in headers:
            headers["Content-Type"] = "application/json"
        content_type = "application/json"
    return {"method": method, "headers": headers, "body": body, "content_type": content_type}


def _redacted_url(url: str) -> str:
    # GHSA-f6pp-m653-9r8r #2: log scheme + host only, never the path or
    # query. Discord/Slack/Teams webhooks carry the auth secret in the URL
    # path (e.g. .../webhooks/<id>/<TOKEN>); logging the full URL at INFO
    # persisted the secret into container stdout, docker journal, and any
    # log-aggregation the operator has hooked up.
    from urllib.parse import urlparse
    try:
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}/…" if parsed.netloc else "<invalid-url>"
    except ValueError:
        return "<unparseable-url>"


async def _execute_webhook(action: dict, context: Dict[str, Any], rule_name: str):
    """Fire an HTTP request to an external URL."""
    url = action.get("url")
    if not url:
        logger.warning("Webhook action missing URL, skipping")
        return _skipped("no URL configured")

    # SSRF guard (GHSA-7f74-569m-w73h): reject internal/non-public targets at
    # fire time. Caught here so a stored rule cannot reach docker-internal
    # services, loopback, or cloud metadata.
    try:
        await validate_outbound_url(url)
    except OutboundURLError as exc:
        logger.warning("Webhook for rule %r rejected: %s", rule_name, _scrub_secret_text(str(exc), url))
        return _failed(f"target rejected: {_scrub_secret_text(str(exc), url)}")

    req = _render_webhook(action, context, rule_name)
    redacted_url = _redacted_url(url)
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            if req["method"] == "GET":
                resp = await client.get(url, headers=req["headers"])
            else:
                resp = await client.request(req["method"], url, headers=req["headers"], content=req["body"])
    except Exception as e:
        detail = _error_detail(e, url)
        logger.error(f"Webhook failed for rule '{rule_name}' ({redacted_url}): {detail}")
        return _failed(detail)
    code = getattr(resp, "status_code", None)
    if isinstance(code, int) and code >= 400:
        logger.warning(f"Webhook for rule '{rule_name}' → {redacted_url} answered HTTP {code}")
        return _failed(f"HTTP {code}")
    logger.info(f"Webhook fired for rule '{rule_name}' → {redacted_url}")
    return _ok(f"HTTP {code}" if isinstance(code, int) else "sent")


async def _add_tags_plan(db: AsyncSession, action: dict, context: Dict[str, Any], rule_name: str):
    """(target, tags to add, already-present tags) for an add_tags action,
    or (None, [], [], reason) when it can't apply."""
    from models.finding import Tag
    from sqlalchemy.orm import selectinload

    resource_type = context.get("resource_type", "")
    resource_id = context.get("resource_id")
    tag_ids = action.get("tag_ids") or []

    if not tag_ids or not resource_id:
        logger.warning(f"add_tags action in '{rule_name}' missing tag_ids or resource_id")
        return None, [], [], "missing tags or triggering resource"

    tags = (await db.execute(select(Tag).where(Tag.id.in_(tag_ids)))).scalars().all()
    if not tags:
        logger.warning(f"add_tags action in '{rule_name}': none of {tag_ids} resolved to tags")
        return None, [], [], "none of the tags exist"

    if resource_type == "finding":
        from models.finding import Finding
        target = (await db.execute(
            select(Finding).where(Finding.id == resource_id).options(selectinload(Finding.tags))
        )).scalar_one_or_none()
    elif resource_type == "testcase":
        from models.testcase import TestCase
        target = (await db.execute(
            select(TestCase).where(TestCase.id == resource_id).options(selectinload(TestCase.tags))
        )).scalar_one_or_none()
    else:
        logger.warning(f"add_tags action in '{rule_name}': unsupported resource_type '{resource_type}'")
        return None, [], [], f"resource type {resource_type!r} has no tags"

    if not target:
        logger.warning(f"add_tags action in '{rule_name}': {resource_type} {resource_id} not found")
        return None, [], [], f"{resource_type} not found"

    existing_ids = {t.id for t in (target.tags or [])}
    to_add = [t for t in tags if t.id not in existing_ids]
    present = [t for t in tags if t.id in existing_ids]
    return target, to_add, present, None


async def _execute_add_tags(
    db: AsyncSession, action: dict, context: Dict[str, Any], rule_name: str
):
    """Apply tags to the resource that triggered the rule.

    Currently supports finding and testcase resource types, since those are
    the only resources with a `tags` relationship today.
    """
    target, to_add, _present, reason = await _add_tags_plan(db, action, context, rule_name)
    if target is None:
        return _skipped(reason)
    for tag in to_add:
        target.tags.append(tag)
    if to_add:
        logger.info(f"add_tags fired by '{rule_name}': added {len(to_add)} tag(s) to "
                    f"{context.get('resource_type')} {context.get('resource_id')}")
        return _ok(f"added {_plural(len(to_add), 'tag')}")
    return _skipped("tags already present")


def _email_recipients(action: dict, rule_name: str) -> tuple[list[str], list[str]]:
    """(recipients to send to, recipients dropped by the domain allowlist)."""
    recipients = action.get("recipients", []) or []
    if isinstance(recipients, str):
        recipients = [r.strip() for r in recipients.split(",") if r.strip()]

    # Fire-time domain allowlist (GHSA-3ccf-qpj4-vpx8 follow-up). The
    # save-time validator on ActionSchema.recipients already enforces this,
    # but the env var can tighten after a rule was saved — re-check here so
    # a previously-saved rule whose recipient now falls outside the list
    # gets filtered rather than delivered.
    import config
    allow = config.email_domain_allowlist()
    if allow is None:
        return list(recipients), []
    kept, dropped = [], []
    for to_email in recipients:
        try:
            domain = to_email.rsplit("@", 1)[1].lower()
        except IndexError:
            logger.warning(f"Email action in rule '{rule_name}': dropping malformed address {to_email!r}")
            dropped.append(to_email)
            continue
        if domain not in allow:
            logger.warning(
                f"Email action in rule '{rule_name}': dropping {to_email!r} "
                f"(domain {domain!r} not on AUTOMATION_EMAIL_DOMAIN_ALLOWLIST)"
            )
            dropped.append(to_email)
            continue
        kept.append(to_email)
    return kept, dropped


# Variables an email may still carry when it must leave the details out.
_MINIMAL_EMAIL_VARIABLES = frozenset({"action", "resource_type", "resource_id", "engagement_id", "user_id"})
_EMAIL_VARIABLE = re.compile(r"\{\{\s*([A-Za-z_][\w.]*)\s*\}\}")


def _render_email(action: dict, context: Dict[str, Any], rule_name: str, *, minimal: bool = False,
                  product: str = "RedWire") -> Dict[str, str]:
    """Subject and plain-text message of an email action. ``{{ name }}`` and
    ``{{name}}`` both work; an unknown name stays as typed, and a value is
    never expanded again. The layout escapes the result (GHSA-m28w-p732-3rm5).
    ``minimal``: titles, details and other content are left out."""
    def fill(text: str) -> str:
        def value(m):
            key = m.group(1)
            if key not in context:
                return m.group(0)
            if minimal and key not in _MINIMAL_EMAIL_VARIABLES:
                return f"[see {product}]"
            return "" if context[key] is None else str(context[key])
        return _EMAIL_VARIABLE.sub(value, text)

    subject = fill(action.get("subject") or "") or f"{product}: {rule_name}"
    if action.get("body_template"):
        message = fill(action["body_template"])
    elif minimal:
        message = f"Sign in to {product} to see the details."
    else:
        # A readable summary, not the raw event.
        message = str(context.get("details") or f"Automation rule '{rule_name}' fired.")
    return {"subject": subject.replace("\r", " ").replace("\n", " "), "message": message}


async def _email_setup(db: AsyncSession, context: Dict[str, Any]):
    """(the site's email config, whether the details must be left out)."""
    from utils import email_templates
    config = await email_templates.load_config(db)
    minimal = (config.brand.content_level == "minimal"
               or await email_templates.must_be_minimal(db, context.get("engagement_id")))
    return config, minimal


async def _engagement_name(db: AsyncSession, engagement_id: Optional[str]) -> Optional[str]:
    from models.engagement import Engagement
    if not engagement_id:
        return None
    return (await db.execute(select(Engagement.name).where(Engagement.id == engagement_id))).scalar_one_or_none()


async def _execute_email(
    db: AsyncSession, action: dict, context: Dict[str, Any], rule_name: str
):
    """Fire an email using the SMTP service."""
    from utils import email_templates
    from utils.email_service import send_rendered
    from utils.site_url import absolute_url

    recipients, dropped = _email_recipients(action, rule_name)
    if not recipients:
        if dropped:
            logger.warning(
                f"Email action in rule '{rule_name}': all recipients filtered by "
                f"AUTOMATION_EMAIL_DOMAIN_ALLOWLIST. Skipping."
            )
            return _skipped(f"all {_plural(len(dropped), 'recipient')} filtered by the domain allowlist")
        logger.warning(f"Email action in rule '{rule_name}' has no recipients. Skipping.")
        return _skipped("no recipients")

    config, minimal = await _email_setup(db, context)
    rendered = _render_email(action, context, rule_name, minimal=minimal, product=config.brand.product_name)
    meta = [("Trigger", str(context.get("action") or "").replace("_", " ")),
            ("Type", str(context.get("resource_type") or "").replace("_", " "))]
    if not minimal:
        meta += [("Record", context.get("resource_name")),
                 ("Engagement", await _engagement_name(db, context.get("engagement_id")))]
    email = email_templates.automation(
        config, rule_name=rule_name, subject=rendered["subject"], message=rendered["message"],
        link=absolute_url(_notification_link(context)), meta=tuple(meta))

    sent = 0
    errors: list[str] = []
    for to_email in recipients:
        try:
            result = await send_rendered(db, to_email, email)
        except Exception as e:
            logger.error(f"Email action failed for rule '{rule_name}': {e}")
            errors.append(_error_detail(e))
            continue
        if result is False:  # SMTP disabled / not configured
            errors.append("not sent (SMTP disabled or not configured)")
        else:
            sent += 1
    logger.info(f"Email action executed for rule '{rule_name}' → {sent}/{len(recipients)} sent")
    extra = f", {len(dropped)} filtered by the domain allowlist" if dropped else ""
    if not errors:
        return _ok(f"sent to {_plural(sent, 'recipient')}{extra}")
    first = errors[0]
    if sent:
        return _failed(f"sent to {sent} of {len(recipients)}; {first}{extra}")
    return _failed(f"{first}{extra}")


# ── main entry point ──────────────────────────────────────────────────

_ACTION_EXECUTORS = {
    "notify_users": _execute_notify_users,
    "notify_role": _execute_notify_role,
    "webhook": _execute_webhook,
    "email": _execute_email,
    "add_tags": _execute_add_tags,
}


def run_status(results: List[Dict[str, Any]]) -> str:
    """Overall status of a run from its per-action results: SKIPPED when
    nothing ran, FAILED when every action that ran failed, PARTIAL when
    some failed and some succeeded, else SUCCESS."""
    statuses = [r.get("status") for r in results]
    failed = statuses.count("FAILED")
    succeeded = statuses.count("SUCCESS")
    if not failed and not succeeded:
        return "SKIPPED"
    if failed and succeeded:
        return "PARTIAL"
    return "FAILED" if failed else "SUCCESS"


async def _record_run(db: AsyncSession, rule: Any, trigger_type: str, context: Dict[str, Any],
                      started: datetime, finished: datetime, status: str,
                      results: List[Dict[str, Any]]) -> None:
    """Write the run log row and prune the rule's history, in a SAVEPOINT.

    Never raises: a failed write is logged and dropped, so it can't undo the
    actions that already ran or fail the triggering request."""
    from sqlalchemy import delete
    from models.automation import AutomationRun, RUN_HISTORY_PER_RULE
    rule_id = getattr(rule, "id", None)
    if not rule_id:
        return
    try:
        resource_name = context.get("resource_name")
        async with db.begin_nested():
            db.add(AutomationRun(
                rule_id=rule_id,
                trigger_type=str(trigger_type or "")[:64],
                resource_type=str(context.get("resource_type"))[:64] if context.get("resource_type") else None,
                resource_id=str(context.get("resource_id")) if context.get("resource_id") else None,
                resource_name=str(resource_name)[:255] if resource_name else None,
                engagement_id=context.get("engagement_id") or None,
                started_at=started,
                finished_at=finished,
                status=status,
                action_results=results,
            ))
            await db.flush()
            # Retention: the rule's newest RUN_HISTORY_PER_RULE runs.
            older = (
                select(AutomationRun.id)
                .where(AutomationRun.rule_id == rule_id)
                .order_by(AutomationRun.started_at.desc(), AutomationRun.id.desc())
                .offset(RUN_HISTORY_PER_RULE)
            )
            await db.execute(
                delete(AutomationRun)
                .where(AutomationRun.rule_id == rule_id, AutomationRun.id.in_(older))
                .execution_options(synchronize_session=False)
            )
    except Exception as e:
        logger.warning("Automation run log for rule %s not written: %s", rule_id, e)


async def execute_rule_actions(
    db: AsyncSession,
    rule: Any,
    context: Dict[str, Any],
    *,
    trigger_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute all actions for a single rule, write its run log entry and
    update its trigger stats. Returns {"status", "action_results"}.

    Can be called directly (e.g. from a /run endpoint) or from evaluate_rules().
    Does NOT commit — the caller is responsible for committing.
    """
    actions = rule.actions or []
    rule_is_personal = getattr(rule, "owner_user_id", None) is not None
    logger.debug(f"[AUTOMATION] Executing {len(actions)} action(s) for rule '{rule.name}' (personal={rule_is_personal})")
    started = datetime.utcnow()
    results: List[Dict[str, Any]] = []

    for index, action_config in enumerate(actions):
        action_type = action_config.get("type") if isinstance(action_config, dict) else None
        executor = _ACTION_EXECUTORS.get(action_type)
        if not executor:
            logger.warning(f"[AUTOMATION] Unknown action type '{action_type}' in rule '{rule.name}'")
            results.append({"index": index, "type": str(action_type), **_skipped("unknown action type")})
            continue

        url = action_config.get("url") if action_type == "webhook" else None
        try:
            if action_type == "notify_users":
                outcome = await executor(db, action_config, context, rule.name,
                                         rule_is_personal=rule_is_personal)
            elif action_type in ("notify_role", "email", "add_tags"):
                outcome = await executor(db, action_config, context, rule.name)
            else:
                outcome = await executor(action_config, context, rule.name)
            outcome = outcome or _ok("")
            logger.debug(f"[AUTOMATION] Action '{action_type}' → {outcome['status']}")
        except Exception as e:
            outcome = _failed(_error_detail(e, url))
            logger.warning(f"[AUTOMATION] Action '{action_type}' FAILED: {outcome['detail']}")
            logger.error(f"Action '{action_type}' failed in rule '{rule.name}': {outcome['detail']}")
        results.append({"index": index, "type": action_type, **outcome})

    status = run_status(results)
    await _record_run(db, rule, trigger_type or context.get("action") or "", context,
                      started, datetime.utcnow(), status, results)

    # Update trigger stats. The count is incremented in SQL: a Python
    # read-modify-write lost increments when two events fired the same rule
    # concurrently (each background run has its own session).
    rule.last_triggered_at = datetime.utcnow()
    rule.trigger_count = func.coalesce(type(rule).trigger_count, 0) + 1
    return {"status": status, "action_results": results}


def rule_in_scope(rule: Any, context: Dict[str, Any]) -> bool:
    """Whether a rule may fire for this event: a global rule (no
    engagement) or one scoped to the event's engagement, and for a personal
    rule an event its owner caused (GHSA-jvcx-44v2-gc9m)."""
    rule_eng = getattr(rule, "engagement_id", None)
    if rule_eng is not None and rule_eng != context.get("engagement_id"):
        return False
    owner = getattr(rule, "owner_user_id", None)
    return owner is None or owner == context.get("user_id")


async def evaluate_rule(
    db: AsyncSession,
    rule: Any,
    trigger_type: str,
    context: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Evaluate one rule against one event: run its actions (and log the
    run) when its conditions match. Returns the run summary, or None when
    the conditions didn't match. Does NOT commit."""
    conditions = rule.conditions or []
    logger.debug(f"[AUTOMATION] Evaluating rule '{rule.name}' with {len(conditions)} condition(s)")
    if not _all_conditions_match(conditions, context):
        logger.debug(f"[AUTOMATION] Rule '{rule.name}' → conditions did NOT match, skipping")
        return None
    logger.debug(f"[AUTOMATION] Rule '{rule.name}' → MATCHED! Executing actions")
    return await execute_rule_actions(db, rule, context, trigger_type=trigger_type)


async def evaluate_rules(
    db: AsyncSession,
    trigger_type: str,
    context: Dict[str, Any],
):
    """Evaluate all enabled automation rules matching the trigger_type.

    Called from create_activity_log after every event.
    """
    from models.automation import AutomationRule, SCHEDULED_TRIGGERS

    # Manual-only rules are never triggered automatically; scheduled ones
    # only by the scheduler (utils.automation_schedule), per rule.
    if trigger_type == "manual" or trigger_type in SCHEDULED_TRIGGERS:
        return

    # GHSA-jvcx-44v2-gc9m: dispatch must be tenant-aware. Match a rule iff
    # it's either global (engagement_id IS NULL, admin-curated) or scoped to
    # the engagement that raised this event. If the event has no engagement
    # context, only global rules can match — non-global rules can't fire for
    # events outside their engagement.
    #
    # Personal rules (owner_user_id set) additionally require that the event
    # was caused by the owner — filtered post-query so we don't have to
    # dispatch both branches into SQL. Owner match is on ``context.user_id``
    # (the actor of the activity).
    from sqlalchemy import or_
    event_engagement_id = context.get("engagement_id")

    # GHSA-cjgm-6cr5-j3x2: outer try/except guards the query path only.
    # Per-rule failures are caught one level down so one rule's exception
    # can't suppress every other tenant's rules on the same event.
    try:
        if event_engagement_id:
            scope_clause = or_(
                AutomationRule.engagement_id.is_(None),
                AutomationRule.engagement_id == event_engagement_id,
            )
        else:
            scope_clause = AutomationRule.engagement_id.is_(None)
        result = await db.execute(
            select(AutomationRule).where(
                AutomationRule.trigger_type == trigger_type,
                AutomationRule.is_enabled == True,
                scope_clause,
            )
        )
        rules = result.scalars().all()
    except Exception as e:
        logger.warning(f"[AUTOMATION] ENGINE QUERY ERROR: {e}")
        logger.error(f"Automation engine query error: {e}")
        return

    # Drop personal rules whose owner didn't cause this event. Keeps
    # notifications scoped to "things I did" rather than the full org firehose.
    rules = [r for r in rules if rule_in_scope(r, context)]

    logger.debug(f"[AUTOMATION] evaluate_rules: trigger='{trigger_type}', found {len(rules)} rule(s), context keys={list(context.keys())}")
    if context.get('status'):
        logger.debug(f"[AUTOMATION]   context status='{context.get('status')}', severity='{context.get('severity')}'")

    for rule in rules:
        try:
            await evaluate_rule(db, rule, trigger_type, context)
        except Exception as e:
            # One bad rule shouldn't suppress the others. Log with rule.id so
            # an admin can find and delete the offender.
            logger.warning(
                "Automation rule %s ('%s') failed evaluation: %s",
                rule.id, rule.name, e,
            )
            logger.warning(f"[AUTOMATION] Rule '{rule.name}' (id={rule.id}) FAILED: {e}")

    # Note: do NOT commit here — caller (create_activity_log) commits
    # after all rule evaluations complete


# ── dry run ───────────────────────────────────────────────────────────

def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    return str(getattr(value, "value", value))


async def _user_refs(db: AsyncSession, ids: List[str]) -> List[Dict[str, Any]]:
    from models.user import User
    if not ids:
        return []
    rows = (await db.execute(select(User.id, User.username, User.full_name).where(User.id.in_(ids)))).all()
    by_id = {r.id: {"id": r.id, "username": r.username, "full_name": r.full_name} for r in rows}
    return [by_id[i] for i in ids if i in by_id]


async def preview_rule(db: AsyncSession, rule: Any, context: Dict[str, Any]) -> Dict[str, Any]:
    """Dry run: evaluate the rule's conditions against ``context`` and
    resolve what each action would do, with its parameters. Sends nothing
    (no notifications, email, webhook or tag change) and writes nothing.

    Webhook targets are shown masked and header values are left out; the
    SSRF check still runs (it resolves the host, it doesn't connect)."""
    from utils.automation_secrets import mask_url

    conditions = []
    for c in rule.conditions or []:
        conditions.append({
            "field": c.get("field"), "operator": c.get("operator"), "value": c.get("value"),
            "actual": _jsonable(_condition_actual(c.get("field", ""), context)),
            "matched": _match_condition(c, context),
        })
    would_fire = all(c["matched"] for c in conditions)
    rule_is_personal = getattr(rule, "owner_user_id", None) is not None

    actions = []
    for index, action in enumerate(rule.actions or []):
        action_type = action.get("type") if isinstance(action, dict) else None
        params: Dict[str, Any] = {}
        status, detail = "WOULD_RUN", ""
        try:
            if action_type in ("notify_users", "notify_role"):
                if action_type == "notify_users":
                    ids, skipped = await _notify_users_recipients(db, action, context, rule.name)
                else:
                    ids, skipped = await _role_recipients(db, action, context)
                    params["role"] = _action_role(action)
                params.update({
                    "recipients": await _user_refs(db, ids),
                    "skipped_recipients": skipped,
                    "title": f"⚡ {rule.name}",
                    "message": action.get("message", f"Automation '{rule.name}' triggered"),
                    "link": _notification_link(context),
                })
                if not ids:
                    status, detail = "WOULD_SKIP", "no eligible recipients"
                elif (action_type == "notify_users" and not rule_is_personal
                      and context.get("action") != "manual" and context.get("user_id") in ids):
                    detail = "the event's actor is not notified about their own action"
            elif action_type == "webhook":
                url = action.get("url")
                if not url:
                    status, detail = "WOULD_SKIP", "no URL configured"
                else:
                    req = _render_webhook(action, context, rule.name)
                    params.update({
                        "method": req["method"], "url": mask_url(url),
                        "header_names": sorted(req["headers"]), "content_type": req["content_type"],
                        "body": req["body"] if req["method"] != "GET" else None,
                    })
                    try:
                        await validate_outbound_url(url)
                        params["target_allowed"] = True
                    except OutboundURLError as exc:
                        params["target_allowed"] = False
                        status, detail = "WOULD_FAIL", f"target rejected: {_scrub_secret_text(str(exc), url)}"
            elif action_type == "email":
                kept, dropped = _email_recipients(action, rule.name)
                config, minimal = await _email_setup(db, context)
                rendered = _render_email(action, context, rule.name, minimal=minimal,
                                         product=config.brand.product_name)
                params.update({"recipients": kept, "filtered_recipients": dropped,
                               "subject": rendered["subject"], "body": rendered["message"]})
                if not kept:
                    status, detail = "WOULD_SKIP", "no recipients" + (" left after the domain allowlist" if dropped else "")
            elif action_type == "add_tags":
                target, to_add, present, reason = await _add_tags_plan(db, action, context, rule.name)
                params.update({
                    "resource_type": context.get("resource_type"), "resource_id": context.get("resource_id"),
                    "tags_to_add": [t.name for t in to_add], "tags_already_present": [t.name for t in present],
                })
                if target is None:
                    status, detail = "WOULD_SKIP", reason or ""
                elif not to_add:
                    status, detail = "WOULD_SKIP", "tags already present"
            else:
                status, detail = "WOULD_SKIP", "unknown action type"
        except Exception as e:
            status, detail = "ERROR", _error_detail(e, action.get("url") if isinstance(action, dict) else None)
        actions.append({"index": index, "type": str(action_type), "status": status,
                        "detail": detail[:_DETAIL_MAX], "params": params})

    return {"conditions": conditions, "would_fire": would_fire, "actions": actions}
