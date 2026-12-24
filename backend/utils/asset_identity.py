"""Matching assets by identifier.

An asset's identifier (IP, hostname, URL) is unique within its engagement,
ignoring case and surrounding whitespace — the database enforces it with
uq_assets_engagement_identifier_ci on (engagement_id, lower(btrim(identifier))).
Every place that creates or looks up an asset by identifier goes through
these helpers so they agree on what "the same host" means (imports matched
case-insensitively, spray case-sensitively, single create not at all).
"""
import re
from typing import Optional

from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from models.asset import Asset


def normalize_identifier(raw: str) -> str:
    """The stored form: surrounding whitespace removed, case kept."""
    return (raw or "").strip()


def identifier_key(raw: str) -> str:
    """The comparison form, matching the unique index."""
    return normalize_identifier(raw).lower()


# ── The host an identifier names, for matching across engagements ─────────
# "Seen before" compares hosts, not identifier strings: a scheme, path,
# user info and port are dropped, so 10.0.0.5, 10.0.0.5:443 and
# https://10.0.0.5/login are the same host. host_key and host_key_sql must
# stay the same rules (Python for the asset at hand, SQL for the candidates).
_SCHEME = r'^[a-z][a-z0-9+.-]*://'
_REST = r'[/?#].*$'
_USERINFO = r'^.*@'
_HOST_PORT = r'^[^:]*:[0-9]+$'     # one colon then digits: host:port (not IPv6)
_PORT = r':[0-9]+$'
_BRACKETED = r'^\[([^]]*)\]'      # [IPv6]:port
_IP_LIKE = r'^[0-9.]+$'


def host_key(raw: str) -> str:
    """The host an identifier names, lowercased: no scheme, path, user info,
    port, IPv6 brackets or trailing dot."""
    s = identifier_key(raw)
    s = re.sub(_SCHEME, '', s)
    s = re.sub(_REST, '', s)
    s = re.sub(_USERINFO, '', s)
    m = re.match(_BRACKETED, s)
    if m:
        s = m.group(1)
    elif re.match(_HOST_PORT, s):
        s = re.sub(_PORT, '', s)
    return s.rstrip('.')


def host_key_sql(column):
    """host_key as a SQL expression over an identifier column."""
    s = func.lower(func.btrim(column))
    s = func.regexp_replace(s, _SCHEME, '')
    s = func.regexp_replace(s, _REST, '')
    s = func.regexp_replace(s, _USERINFO, '')
    s = case(
        (s.op('~')(_BRACKETED), func.substring(s, _BRACKETED)),
        (s.op('~')(_HOST_PORT), func.regexp_replace(s, _PORT, '')),
        else_=s,
    )
    return func.rtrim(s, '.')


def _is_ip(key: str) -> bool:
    return ':' in key or bool(re.match(_IP_LIKE, key))


def same_host(column, key: str):
    """A SQL condition: the identifier in ``column`` names the host ``key``
    (a host_key). An IP matches the same IP (with or without a port); a
    short hostname matches itself and any FQDN starting with it (web01 ~
    web01.corp.local), and an FQDN matches itself and its short name. Two
    FQDNs match only when equal (web01.a.com is not web01.b.com)."""
    host = host_key_sql(column)
    if not key:
        return literal(False)
    if _is_ip(key):
        return host == key
    if '.' not in key:
        return or_(host == key, and_(func.split_part(host, '.', 1) == key,
                                     host.like('%.%'), ~host.op('~')(_IP_LIKE)))
    return or_(host == key, host == key.split('.', 1)[0])


async def load_assets_by_key(db: AsyncSession, engagement_id: str, *, with_ports: bool = False) -> dict[str, Asset]:
    """Every asset in the engagement keyed by identifier_key — for imports,
    which match many rows against the existing set in memory."""
    q = select(Asset).where(Asset.engagement_id == engagement_id)
    if with_ports:
        q = q.options(selectinload(Asset.ports))
    return {identifier_key(a.identifier): a for a in (await db.execute(q)).scalars().all()}


async def find_asset(db: AsyncSession, engagement_id: str, identifier: str,
                     *, exclude_id: Optional[str] = None) -> Optional[Asset]:
    """The engagement's asset with this identifier, if any."""
    q = select(Asset).where(
        Asset.engagement_id == engagement_id,
        func.lower(func.btrim(Asset.identifier)) == identifier_key(identifier),
    )
    if exclude_id:
        q = q.where(Asset.id != exclude_id)
    return (await db.execute(q.limit(1))).scalars().first()
