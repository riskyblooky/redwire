"""infra_lifecycle.py — infrastructure lifecycle helpers: infra type
validation, the opt-in DNS check, and the daily domain expiry job.

- ``resolve_infra_type`` maps a type onto the configured ``infra`` types
  (case- and separator-insensitive, as utils.asset_types does for assets).
- ``check_domain_dns`` resolves A / AAAA / CNAME with dnspython and compares
  the addresses with the linked servers' ``ip_address``. Admin opt-in
  (``INFRA_DNS_CHECK_KEY`` in auth_settings), run on request only; no WHOIS,
  no categorisation lookups.
- ``run_domain_expiry_check`` / ``run_server_expiry_check`` notify
  ``infra_edit`` holders when a domain / server is 30 / 14 / 3 days from
  expiry or has expired, once per threshold, and mark expired ones EXPIRED
  unless they auto-renew (``run_infra_expiry_check`` runs both).
- ``usage_for`` / ``infra_summary``: who is using what (current assignments,
  idle days, with engagement names only where the caller can view them) and
  the counts and spend behind the Infrastructure page's summary strip.
"""

from __future__ import annotations

import ipaddress
import logging
import os
from datetime import date, datetime
from typing import Iterable, Optional
from urllib.parse import quote

from fastapi import HTTPException
from decimal import Decimal

from sqlalchemy import and_, case, exists, false, func, literal, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from utils.asset_types import type_key

logger = logging.getLogger(__name__)

INFRA_DNS_CHECK_KEY = "infra_dns_check_enabled"
INFRA_CURRENCY_KEY = "infra_currency"
DEFAULT_CURRENCY = "USD"
EXPIRY_THRESHOLDS = (30, 14, 3)
EXPIRED_NOTICE = 0  # last_expiry_notice_days once the "expired" notice went out
DNS_RECORD_TYPES = ("A", "AAAA", "CNAME")


# ── Infra types ─────────────────────────────────────────────────

async def configured_infra_types(db: AsyncSession) -> list[str]:
    from models.configurable_type import ConfigurableType
    rows = await db.execute(
        select(ConfigurableType.name)
        .where(ConfigurableType.category == "infra")
        .order_by(ConfigurableType.sort_order)
    )
    return list(rows.scalars().all())


def match_type(raw: Optional[str], configured: Iterable[str]) -> Optional[str]:
    """The configured type ``raw`` names (any case / separator), or None."""
    if not raw or not raw.strip():
        return None
    return {type_key(n): n for n in configured}.get(type_key(raw))


async def resolve_infra_type(raw: Optional[str], db: AsyncSession) -> str:
    """Canonical configured infra type for ``raw``; 400 when it names none.
    With no infra types configured at all, the value is kept as sent."""
    value = (raw or "").strip()
    if not value:
        raise HTTPException(status_code=400, detail="Infrastructure type is required")
    configured = await configured_infra_types(db)
    if not configured:
        return value
    match = match_type(value, configured)
    if match is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown infrastructure type '{value}'. Configured types: {', '.join(configured)}",
        )
    return match


async def normalize_purpose(raw: Optional[str], db: AsyncSession) -> Optional[str]:
    """An assignment's purpose: a configured infra type's canonical name
    when it names one, else the free text as typed (blank -> None)."""
    value = (raw or "").strip()
    if not value:
        return None
    return match_type(value, await configured_infra_types(db)) or value


# ── DNS check setting ───────────────────────────────────────────

async def dns_check_enabled(db: AsyncSession) -> bool:
    from models.auth_settings import AuthSetting
    row = await db.get(AuthSetting, INFRA_DNS_CHECK_KEY)
    return bool(row and str(row.value or "").strip().lower() == "true")


async def infra_currency(db: AsyncSession) -> str:
    from models.auth_settings import AuthSetting
    row = await db.get(AuthSetting, INFRA_CURRENCY_KEY)
    value = str(row.value or "").strip().upper() if row else ""
    return value if len(value) == 3 and value.isalpha() else DEFAULT_CURRENCY


# ── DNS resolution ──────────────────────────────────────────────

def _dns_timeout() -> float:
    try:
        return max(0.5, min(float(os.getenv("INFRA_DNS_TIMEOUT", "3")), 10.0))
    except ValueError:
        return 3.0


async def _resolve(name: str, rdtype: str) -> list[str]:
    """One lookup through the system resolvers, with a short timeout. Raises
    dnspython's exceptions; tests replace this function."""
    import dns.asyncresolver
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = resolver.timeout = _dns_timeout()
    answer = await resolver.resolve(name, rdtype, raise_on_no_answer=False)
    if answer.rrset is None:
        return []
    return [r.to_text().rstrip(".") for r in answer.rrset]


def _dns_error(exc: Exception) -> str:
    import dns.exception
    import dns.resolver
    if isinstance(exc, dns.resolver.NXDOMAIN):
        return "No such domain (NXDOMAIN)"
    if isinstance(exc, dns.resolver.NoNameservers):
        return "No nameserver answered"
    if isinstance(exc, dns.exception.Timeout):
        return "Timed out"
    return type(exc).__name__


def _canonical_ip(value: str) -> Optional[str]:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except (ValueError, AttributeError):
        return None


async def check_domain_dns(name: str, linked_ips: Iterable[Optional[str]]) -> dict:
    """Resolve the domain and compare its addresses with the linked servers'.

    ``matches_linked_servers`` is true when the domain resolves to at least
    one address and every address belongs to a linked server."""
    import asyncio
    records: dict[str, list[str]] = {t: [] for t in DNS_RECORD_TYPES}
    errors: dict[str, str] = {}
    # The three lookups run together, so a dead resolver costs one timeout.
    answers = await asyncio.gather(*(_resolve(name, t) for t in DNS_RECORD_TYPES), return_exceptions=True)
    for rdtype, answer in zip(DNS_RECORD_TYPES, answers):
        if isinstance(answer, Exception):  # NXDOMAIN, timeouts, no nameservers: reported, not raised
            errors[rdtype] = _dns_error(answer)
        else:
            records[rdtype] = answer
    linked = sorted({ip for ip in (_canonical_ip(v) for v in linked_ips if v) if ip})
    resolved = {ip for ip in (_canonical_ip(v) for v in records["A"] + records["AAAA"]) if ip}
    unmatched = sorted(resolved - set(linked))
    return {
        "records": records,
        "matches_linked_servers": bool(resolved) and not unmatched,
        "linked_addresses": linked,
        "unmatched_addresses": unmatched,
        "errors": errors,
    }


# ── Expiry job ──────────────────────────────────────────────────

def expiry_notice_due(expires_on: date, today: date, last_notice: Optional[int]) -> Optional[int]:
    """The threshold to notify for now, or None.

    Past expiry -> EXPIRED_NOTICE (0) once. Otherwise the smallest of 30 / 14 /
    3 days the domain is within, if a smaller-or-equal one wasn't sent yet:
    a run that lands exactly on a threshold sends it, and a missed day still
    sends the threshold it skipped (once)."""
    days = (expires_on - today).days
    if days < 0:
        return EXPIRED_NOTICE if last_notice != EXPIRED_NOTICE else None
    crossed = [t for t in EXPIRY_THRESHOLDS if days <= t]
    if not crossed:
        return None
    due = min(crossed)
    if last_notice is not None and last_notice <= due:
        return None
    return due


def domain_link(name: str) -> str:
    return f"/infrastructure?tab=domains&q={quote(name, safe='')}"


def server_link(name: str) -> str:
    return f"/infrastructure?tab=servers&q={quote(name, safe='')}"


def _expiry_kinds():
    from models.infra_domain import InfraDomain, InfraDomainStatus
    from models.infra_item import InfraItem, InfraStatus
    return {
        "domain": dict(
            model=InfraDomain, label="Domain", expired=InfraDomainStatus.EXPIRED.value,
            burned=InfraDomainStatus.BURNED.value,
            done=[InfraDomainStatus.EXPIRED.value, InfraDomainStatus.RETIRED.value],
            event="domain_expiring", resource_type="infra_domain", link=domain_link,
        ),
        "server": dict(
            model=InfraItem, label="Server", expired=InfraStatus.EXPIRED.value,
            burned=InfraStatus.BURNED.value,
            done=[InfraStatus.EXPIRED.value, InfraStatus.DECOMMISSIONED.value],
            event="server_expiring", resource_type="infra_item", link=server_link,
        ),
    }


def reopen_on_renewal(obj, updates: dict, expired: str, live: str, today: Optional[date] = None) -> None:
    """Renewing an item the daily job marked Expired (its expiry date moved
    past today) puts it back to ``live``: the job skips Expired items, so
    otherwise the new date would never get its notices. A status sent with
    the change wins. Changes ``updates`` in place, before it is applied."""
    new = updates.get("expires_on")
    today = today or datetime.utcnow().date()
    if new is not None and new > today and getattr(obj, "status", None) == expired and "status" not in updates:
        updates["status"] = live


async def _run_expiry_check(db: AsyncSession, kind: str, today: Optional[date]) -> list[dict]:
    """One expiry pass over domains or servers. Commits the caller's session
    when it sent a notice, then writes the activity entries."""
    from auth.permissions import users_with_global_permission
    from models.permission import Permission
    from utils.collaboration import create_activity_log, create_notification

    k = _expiry_kinds()[kind]
    model, label = k["model"], k["label"]
    today = today or datetime.utcnow().date()
    horizon = date.fromordinal(today.toordinal() + max(EXPIRY_THRESHOLDS))
    rows = (await db.execute(
        select(model).where(
            model.expires_on.isnot(None),
            model.expires_on <= horizon,
            model.status.notin_(k["done"]),
        ).order_by(model.expires_on)
    )).scalars().all()

    notices: list[dict] = []
    recipients: Optional[list[str]] = None
    for d in rows:
        due = expiry_notice_due(d.expires_on, today, d.last_expiry_notice_days)
        if due is None:
            continue
        if recipients is None:
            recipients = await users_with_global_permission(Permission.INFRA_EDIT, db)
        days_left = (d.expires_on - today).days
        marked_expired = False
        if due == EXPIRED_NOTICE:
            if d.status == k["burned"]:
                # Burned says more than Expired (don't reuse it): it stays Burned.
                title = f"{label} {d.name} has expired"
                message = f"{d.name} expired on {d.expires_on.isoformat()}; it stays marked Burned."
            elif not d.auto_renew:
                d.status = k["expired"]
                marked_expired = True
                title = f"{label} {d.name} has expired"
                message = f"{d.name} expired on {d.expires_on.isoformat()} and is now marked Expired."
            else:
                title = f"{label} {d.name} passed its expiry date"
                message = (f"{d.name} was due to expire on {d.expires_on.isoformat()}. Auto-renew is on: "
                           "update the expiry date once the renewal goes through.")
        else:
            title = f"{label} {d.name} expires in {days_left} day{'s' if days_left != 1 else ''}"
            message = (f"{d.name} expires on {d.expires_on.isoformat()}"
                       + (" (auto-renew is on)." if d.auto_renew else ". Renew it or let it lapse."))
        d.last_expiry_notice_days = due
        for uid in recipients:
            await create_notification(
                db=db, user_id=uid, event_type=k["event"], title=title, message=message,
                link=k["link"](d.name), skip_self_check=True,
            )
        notices.append({f"{kind}_id": d.id, "name": d.name, "threshold": due, "days_left": days_left,
                        "status": d.status, "marked_expired": marked_expired, "details": message})

    if not notices:
        return notices
    await db.commit()
    for n in notices:
        await create_activity_log(
            db=db, engagement_id=None, user_id=None, action=k["event"],
            resource_type=k["resource_type"], resource_id=n[f"{kind}_id"], resource_name=n["name"],
            details=n["details"],
            extra_context={"days_left": n["days_left"], "status": n["status"]},
        )
    try:
        from routers.infra import _notify_infra_change
        await _notify_infra_change()
    except Exception as e:  # best-effort live nudge
        logger.debug("infra live nudge failed: %s", e)
    return notices


async def run_domain_expiry_check(db: AsyncSession, today: Optional[date] = None) -> list[dict]:
    """One pass of the daily expiry job over domains; returns what it notified.

    Commits the caller's session (notifications, status / notice markers),
    then records a ``domain_expiring`` activity entry per notice (the
    automation trigger of that name runs off it)."""
    return await _run_expiry_check(db, "domain", today)


async def run_server_expiry_check(db: AsyncSession, today: Optional[date] = None) -> list[dict]:
    """The same pass over servers (``server_expiring`` notifications,
    activity entries and automation trigger; lapsed servers become EXPIRED
    unless they auto-renew; decommissioned ones are left alone)."""
    return await _run_expiry_check(db, "server", today)


async def run_infra_expiry_check(db: AsyncSession, today: Optional[date] = None) -> list[dict]:
    """The daily job: domains, then servers."""
    return (await run_domain_expiry_check(db, today)) + (await run_server_expiry_check(db, today))


# ── Usage and the summary strip ─────────────────────────────────

def _kind_cols(kind: str):
    """(model, assignment FK column, statuses that are no longer live)."""
    from models.infra_domain import InfraAssignment, InfraDomain, InfraDomainStatus
    from models.infra_item import InfraItem, InfraStatus
    if kind == "server":
        return InfraItem, InfraAssignment.infra_item_id, [InfraStatus.DECOMMISSIONED.value, InfraStatus.EXPIRED.value]
    return InfraDomain, InfraAssignment.domain_id, [InfraDomainStatus.RETIRED.value, InfraDomainStatus.EXPIRED.value]


def current_assignment(today: date):
    """An assignment running today (started, and not ended before today)."""
    from models.infra_domain import InfraAssignment
    return and_(InfraAssignment.started_on <= today,
                or_(InfraAssignment.ended_on.is_(None), InfraAssignment.ended_on >= today))


def in_use_clause(kind: str, today: date):
    """EXISTS a current assignment of this server / domain (any engagement)."""
    model, fk, _ = _kind_cols(kind)
    return exists().where(fk == model.id, current_assignment(today))


def live_clause(kind: str):
    """Still held (and paid for): not decommissioned / retired / expired."""
    model, _, gone = _kind_cols(kind)
    return model.status.notin_(gone)


def usage_filter(kind: str, usage: str, today: date):
    """The list filter behind the strip's "in use" / "idle" numbers."""
    if usage == "in_use":
        return in_use_clause(kind, today)
    return and_(live_clause(kind), ~in_use_clause(kind, today))


def expiring_filter(kind: str, within_days: int, today: date):
    """Expires within ``within_days`` (or lapsed and not yet marked expired)."""
    model, _, gone = _kind_cols(kind)
    horizon = date.fromordinal(today.toordinal() + within_days)
    return and_(model.expires_on.isnot(None), model.expires_on <= horizon, model.status.notin_(gone))


def monthly_cost_expr(model):
    """SQL for models.infra_item.monthly_cost (to sort by)."""
    from models.infra_item import CostPeriod
    return case(
        (model.cost_period == CostPeriod.YEARLY.value, model.cost_amount / 12),
        (model.cost_period == CostPeriod.ONE_TIME.value, None),
        else_=model.cost_amount,
    )


async def usage_for(db: AsyncSession, user, kind: str, items, today: Optional[date] = None) -> dict:
    """``{item id: schemas.infra.InfraUsage}`` for these servers / domains.

    Every assignment counts for in-use and idle time, but only engagements
    the caller can view (engagement_view, as the history lists) are named;
    current assignments elsewhere are only counted (``restricted_count``)."""
    from auth.rbac import scope_filter
    from models.client import Client
    from models.engagement import Engagement
    from models.infra_domain import InfraAssignment
    from models.permission import Permission
    from schemas.infra import InfraUsage, InfraUsageEngagement

    today = today or datetime.utcnow().date()
    items = list(items)
    if not items:
        return {}
    _, fk, _ = _kind_cols(kind)
    clause = scope_filter(user, InfraAssignment.engagement_id, Permission.ENGAGEMENT_VIEW)
    visible = literal(True) if clause is None else case((clause, true()), else_=false())
    rows = (await db.execute(
        select(InfraAssignment, fk.label("target"), visible.label("visible"),
               Engagement.name, func.coalesce(Client.name, Engagement.client_name))
        .join(Engagement, Engagement.id == InfraAssignment.engagement_id)
        .outerjoin(Client, Client.id == Engagement.client_id)
        .where(fk.in_([i.id for i in items]))
        .order_by(InfraAssignment.started_on.desc())
    )).all()

    by_item: dict[str, list] = {}
    for row in rows:
        by_item.setdefault(row.target, []).append(row)

    out = {}
    for item in items:
        current, restricted, last_end = [], 0, None
        for a, _target, is_visible, eng_name, client_name in by_item.get(item.id, []):
            running = a.started_on <= today and (a.ended_on is None or a.ended_on >= today)
            if running:
                if is_visible:
                    current.append(InfraUsageEngagement(
                        assignment_id=a.id, engagement_id=a.engagement_id, engagement_name=eng_name,
                        client_name=client_name, purpose=a.purpose, started_on=a.started_on,
                        ended_on=a.ended_on))
                else:
                    restricted += 1
            elif a.ended_on is not None and a.ended_on < today:
                last_end = a.ended_on if last_end is None or a.ended_on > last_end else last_end
        in_use = bool(current) or restricted > 0
        idle_since = idle_days = None
        if not in_use:
            # Idle from the day after the last assignment ended, else since creation.
            idle_since = (date.fromordinal(last_end.toordinal() + 1) if last_end
                          else (item.created_at.date() if item.created_at else today))
            idle_days = max(0, (today - idle_since).days)
        out[item.id] = InfraUsage(in_use=in_use, engagements=current, restricted_count=restricted,
                                  idle_since=idle_since, idle_days=idle_days)
    return out


async def infra_summary(db: AsyncSession, today: Optional[date] = None) -> dict:
    """Counts and spend for the summary strip (schemas.infra_domain.InfraSummaryResponse).

    - in use: has a current assignment on any engagement;
    - idle: live (not decommissioned / retired / expired) and not in use;
    - burned: status BURNED; expiring_30: expiring_filter(30);
    - monthly spend: the monthly run rate (yearly / 12, one-time left out) of
      live items; idle spend: the part of it on idle items."""
    from models.infra_item import monthly_cost
    today = today or datetime.utcnow().date()
    result: dict = {"currency": await infra_currency(db)}
    spend = idle_spend = Decimal("0")
    for kind, key in (("server", "servers"), ("domain", "domains")):
        model, _, _ = _kind_cols(kind)
        in_use = in_use_clause(kind, today)
        live = live_clause(kind)
        row = (await db.execute(select(
            func.count(),
            func.count().filter(in_use),
            func.count().filter(and_(live, ~in_use)),
            func.count().filter(model.status == "BURNED"),
            func.count().filter(expiring_filter(kind, 30, today)),
        ).select_from(model))).one()
        result[key] = dict(zip(("total", "in_use", "idle", "burned", "expiring_30"), row))
        costs = (await db.execute(
            select(model.cost_amount, model.cost_period, in_use)
            .where(live, model.cost_amount.isnot(None))
        )).all()
        for amount, period, used in costs:
            m = monthly_cost(amount, period) or Decimal("0")
            spend += m
            if not used:
                idle_spend += m
    result["monthly_spend"] = float(spend.quantize(Decimal("0.01")))
    result["idle_monthly_spend"] = float(idle_spend.quantize(Decimal("0.01")))
    return result
