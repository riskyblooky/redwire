"""Engagement / client filters shared by the global record lists
(GET /findings, /testcases, /assets).

- ``engagement_id`` may repeat. Each named engagement is checked with the
  list's view permission (403 for one the caller can't see), as the single
  value always was.
- ``client_id`` may repeat. Each client must be visible to the caller (404
  otherwise, like the client pages and ``/stats``); with
  ``include_descendants`` (the default, as on the client panel) its
  sub-clients' engagements count too.

Both only narrow: the list's own ``scope_filter`` still applies, so a client
filter never shows a record from an engagement the caller can't view.
"""

from __future__ import annotations

from typing import Iterable, Optional, Sequence, Union

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from auth.rbac import require_engagement_perm

# How many values one repeated id filter may carry.
MAX_FILTER_IDS = 100


def as_list(value: Union[None, str, Sequence[str]]) -> list[str]:
    """A filter value (absent, one id, or several) as a de-duplicated list."""
    if not value:
        return []
    items = [value] if isinstance(value, str) else list(value)
    seen: list[str] = []
    for v in items:
        if v and v not in seen:
            seen.append(v)
    return seen


def check_count(name: str, values: Sequence[str]) -> None:
    from fastapi import HTTPException
    if len(values) > MAX_FILTER_IDS:
        raise HTTPException(status_code=422, detail=f"At most {MAX_FILTER_IDS} values for '{name}'")


async def require_engagements(current_user, engagement_ids: Iterable[str], permission, db: AsyncSession, *,
                              action: str) -> None:
    for eid in engagement_ids:
        await require_engagement_perm(current_user, eid, permission, db, action=action)


async def client_engagements(current_user, client_ids: Sequence[str], include_descendants: bool,
                             db: AsyncSession):
    """None without a client filter, else a subquery of the engagement ids
    of those clients (and, with ``include_descendants``, their sub-clients).
    404 for a client the caller can't see."""
    if not client_ids:
        return None
    from models.engagement import Engagement
    from routers.clients import _ensure_client_visible, get_descendant_client_ids
    for cid in client_ids:
        await _ensure_client_visible(cid, current_user, db)
    ids = set(client_ids)
    if include_descendants:
        ids = await get_descendant_client_ids(db, ids)
    return select(Engagement.id).where(Engagement.client_id.in_(ids)).scalar_subquery()


async def engagement_refs(db: AsyncSession, engagement_ids: Iterable[str]) -> dict[str, dict[str, Optional[str]]]:
    """``{engagement_id: {engagement_name, client_id, client_name}}`` for a
    page of rows, in one query. The client name is the linked client's,
    else the engagement's free-text client name."""
    from models.client import Client
    from models.engagement import Engagement
    ids = {i for i in engagement_ids if i}
    if not ids:
        return {}
    rows = (await db.execute(
        select(Engagement.id, Engagement.name, Engagement.client_id, Engagement.client_name, Client.name)
        .outerjoin(Client, Client.id == Engagement.client_id)
        .where(Engagement.id.in_(ids))
    )).all()
    return {
        eid: {"engagement_name": name, "client_id": client_id, "client_name": linked or free_text}
        for eid, name, client_id, free_text, linked in rows
    }
