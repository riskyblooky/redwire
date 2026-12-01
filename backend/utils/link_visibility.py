"""Linked records embedded in a response follow their own view permission.

A finding, asset, test case, note, vault item or cleanup artifact response
embeds the records linked to it (titles, names, evidence files). Each list is
kept only when the caller holds that type's *_view on the record's engagement,
as the linked record's own GET requires; otherwise it comes back empty. The
record itself is already gated by its route.

Use ``@hide_unviewable_links(ResponseModel)`` under the ``@router`` line. The
route must take ``current_user`` and ``db`` parameters. ORM results are
converted to ``ResponseModel`` first: emptying a relationship on an ORM object
would delete the real links at the next commit.
"""

from __future__ import annotations

import functools
from typing import Any

from pydantic import BaseModel
from starlette.responses import Response

from auth.rbac import viewable_types

# Embedded field -> the record type it carries.
LINK_FIELDS = {
    "evidence": "evidence",
    "assets": "asset", "linked_assets": "asset",
    "testcases": "testcase", "linked_testcases": "testcase",
    "findings": "finding", "linked_findings": "finding",
    "vault_items": "vault", "linked_vault_items": "vault",
    "cleanup_artifacts": "cleanup", "linked_cleanup_artifacts": "cleanup",
}
# Counts that reveal a hidden type's records.
COUNT_FIELDS = {"unresolved_thread_count": "thread"}


async def strip_unviewable_links(user, db, payload: Any) -> Any:
    """Empty the embedded link lists the caller may not view, in place, on
    every Pydantic model or dict in ``payload`` (lists and dict envelopes are
    walked). Anything else, ORM objects included, is left untouched."""
    cache: dict[str, set] = {}

    async def seen_for(engagement_id: str) -> set:
        if engagement_id not in cache:
            cache[engagement_id] = await viewable_types(user, engagement_id, db)
        return cache[engagement_id]

    async def walk(obj: Any) -> None:
        if isinstance(obj, (list, tuple)):
            for item in obj:
                await walk(item)
        elif isinstance(obj, BaseModel):
            engagement_id = getattr(obj, "engagement_id", None)
            if engagement_id:
                seen = await seen_for(engagement_id)
                for field, kind in LINK_FIELDS.items():
                    if kind not in seen and getattr(obj, field, None):
                        setattr(obj, field, [])
                for field, kind in COUNT_FIELDS.items():
                    if kind not in seen and getattr(obj, field, None):
                        setattr(obj, field, 0)
        elif isinstance(obj, dict):
            engagement_id = obj.get("engagement_id")
            if engagement_id and isinstance(engagement_id, str):
                seen = await seen_for(engagement_id)
                for field, kind in LINK_FIELDS.items():
                    if kind not in seen and obj.get(field):
                        obj[field] = []
                for field, kind in COUNT_FIELDS.items():
                    if kind not in seen and obj.get(field):
                        obj[field] = 0
            for value in obj.values():
                if isinstance(value, (list, tuple, dict)):
                    await walk(value)

    await walk(payload)
    return payload


def hide_unviewable_links(model: type[BaseModel]):
    """Route decorator: convert the result to ``model`` (one or a list) and
    strip the embedded links the caller may not view."""

    def convert(value: Any) -> Any:
        if isinstance(value, (BaseModel, dict, Response)) or value is None:
            return value
        return model.model_validate(value)

    def decorate(endpoint):
        @functools.wraps(endpoint)
        async def wrapper(*args, **kwargs):
            result = await endpoint(*args, **kwargs)
            if isinstance(result, list):
                result = [convert(r) for r in result]
            elif isinstance(result, dict) and isinstance(result.get("items"), list):
                # A list envelope: convert its rows, or the strip below would
                # skip them (it leaves ORM objects alone).
                result = {**result, "items": [convert(r) for r in result["items"]]}
            else:
                result = convert(result)
            return await strip_unviewable_links(kwargs["current_user"], kwargs["db"], result)
        return wrapper

    return decorate


async def can_view_record(user, db, record_type: str, record_id: str) -> bool:
    """Whether the caller may view this engagement record (finding, test
    case, note, asset): it exists and they hold its type's *_view on its
    engagement. For global items (intel, infra) keyed by a record id."""
    from sqlalchemy import select

    from models.asset import Asset
    from models.finding import Finding
    from models.note import Note
    from models.testcase import TestCase
    model = {"finding": Finding, "testcase": TestCase, "note": Note, "asset": Asset}.get(record_type)
    if model is None:
        return False
    engagement_id = (await db.execute(select(model.engagement_id).where(model.id == record_id))).scalar_one_or_none()
    if engagement_id is None:
        return False
    return record_type in await viewable_types(user, engagement_id, db)
