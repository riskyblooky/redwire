"""infra_lifecycle.py — infrastructure lifecycle helpers: infra type
validation, the opt-in DNS check, and the daily domain expiry job.

- ``resolve_infra_type`` maps a type onto the configured ``infra`` types
  (case- and separator-insensitive, as utils.asset_types does for assets).
- ``check_domain_dns`` resolves A / AAAA / CNAME with dnspython and compares
  the addresses with the linked servers' ``ip_address``. Admin opt-in
  (``INFRA_DNS_CHECK_KEY`` in auth_settings), run on request only; no WHOIS,
  no categorisation lookups.
- ``run_domain_expiry_check`` notifies ``infra_edit`` holders when a domain
  is 30 / 14 / 3 days from expiry or has expired, once per threshold, and
  marks expired domains EXPIRED unless they auto-renew.
"""

from __future__ import annotations

import ipaddress
import logging
import os
from datetime import date, datetime
from typing import Iterable, Optional
from urllib.parse import quote

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from utils.asset_types import type_key

logger = logging.getLogger(__name__)

INFRA_DNS_CHECK_KEY = "infra_dns_check_enabled"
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


async def run_domain_expiry_check(db: AsyncSession, today: Optional[date] = None) -> list[dict]:
    """One pass of the daily expiry job; returns what it notified.

    Commits the caller's session (notifications, status / notice markers),
    then records a ``domain_expiring`` activity entry per notice (the
    automation trigger of that name runs off it)."""
    from auth.permissions import users_with_global_permission
    from models.infra_domain import InfraDomain, InfraDomainStatus
    from models.permission import Permission
    from utils.collaboration import create_activity_log, create_notification

    today = today or datetime.utcnow().date()
    horizon = date.fromordinal(today.toordinal() + max(EXPIRY_THRESHOLDS))
    domains = (await db.execute(
        select(InfraDomain).where(
            InfraDomain.expires_on.isnot(None),
            InfraDomain.expires_on <= horizon,
            InfraDomain.status.notin_([InfraDomainStatus.EXPIRED.value, InfraDomainStatus.RETIRED.value]),
        ).order_by(InfraDomain.expires_on)
    )).scalars().all()

    notices: list[dict] = []
    recipients: Optional[list[str]] = None
    for d in domains:
        due = expiry_notice_due(d.expires_on, today, d.last_expiry_notice_days)
        if due is None:
            continue
        if recipients is None:
            recipients = await users_with_global_permission(Permission.INFRA_EDIT, db)
        days_left = (d.expires_on - today).days
        marked_expired = False
        if due == EXPIRED_NOTICE:
            if not d.auto_renew:
                d.status = InfraDomainStatus.EXPIRED.value
                marked_expired = True
                title = f"Domain {d.name} has expired"
                message = f"{d.name} expired on {d.expires_on.isoformat()} and is now marked Expired."
            else:
                title = f"Domain {d.name} passed its expiry date"
                message = (f"{d.name} was due to expire on {d.expires_on.isoformat()}. Auto-renew is on: "
                           "update the expiry date once the renewal goes through.")
        else:
            title = f"Domain {d.name} expires in {days_left} day{'s' if days_left != 1 else ''}"
            message = (f"{d.name} expires on {d.expires_on.isoformat()}"
                       + (" (auto-renew is on)." if d.auto_renew else ". Renew it or let it lapse."))
        d.last_expiry_notice_days = due
        for uid in recipients:
            await create_notification(
                db=db, user_id=uid, event_type="domain_expiring", title=title, message=message,
                link=domain_link(d.name), skip_self_check=True,
            )
        notices.append({"domain_id": d.id, "name": d.name, "threshold": due, "days_left": days_left,
                        "status": d.status, "marked_expired": marked_expired, "details": message})

    if not notices:
        return notices
    await db.commit()
    for n in notices:
        await create_activity_log(
            db=db, engagement_id=None, user_id=None, action="domain_expiring",
            resource_type="infra_domain", resource_id=n["domain_id"], resource_name=n["name"],
            details=n["details"],
            extra_context={"days_left": n["days_left"], "status": n["status"]},
        )
    try:
        from routers.infra import _notify_infra_change
        await _notify_infra_change()
    except Exception as e:  # best-effort live nudge
        logger.debug("infra live nudge failed: %s", e)
    return notices
