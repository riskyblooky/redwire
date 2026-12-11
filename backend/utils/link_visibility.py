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

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from auth.dependencies import get_current_user
from auth.rbac import viewable_types
from database import get_db
from models.user import User

# Embedded field -> the record type it carries.
LINK_FIELDS = {
    "evidence": "evidence",
    "assets": "asset", "linked_assets": "asset",
    "testcases": "testcase", "linked_testcases": "testcase",
    "findings": "finding", "linked_findings": "finding",
    "vault_items": "vault_item", "linked_vault_items": "vault_item",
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


# The far side of a link route (``/{subject_id}/<collection>/{other_id}``):
# its path parameter -> (record type, model path, label).
_LINK_TARGETS = {
    "finding_id": ("finding", "models.finding.Finding", "Finding"),
    "testcase_id": ("testcase", "models.testcase.TestCase", "Test case"),
    "asset_id": ("asset", "models.asset.Asset", "Asset"),
    "vault_item_id": ("vault_item", "models.vault.VaultItem", "Vault item"),
    "cleanup_artifact_id": ("cleanup", "models.cleanup_artifact.CleanupArtifact", "Cleanup artifact"),
}


async def _require_linked_record_view(request, current_user, db) -> None:
    """Route dependency for link / unlink routes: the record on the far side
    must be one the caller may view (its type's *_view on its engagement),
    as its own GET requires. Otherwise 404 with that record's usual "not
    found", so a hidden record's existence doesn't show. A missing record is
    left to the handler's own 404. The near side's edit check stays in the
    handler."""
    import importlib

    from sqlalchemy import select
    from fastapi import HTTPException

    path = request.scope["route"].path
    param = path.rsplit("{", 1)[-1].rstrip("}")
    record_type, model_path, label = _LINK_TARGETS[param]
    module, _, name = model_path.rpartition(".")
    model = getattr(importlib.import_module(module), name)
    engagement_id = (await db.execute(
        select(model.engagement_id).where(model.id == request.path_params[param]))).scalar_one_or_none()
    if engagement_id is None:
        return
    if record_type not in await viewable_types(current_user, engagement_id, db):
        raise HTTPException(status_code=404, detail=f"{label} not found")



async def linked_record_view(request: Request, current_user: User = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)) -> None:
    """Use as ``dependencies=[Depends(linked_record_view)]`` on a link or
    unlink route."""
    await _require_linked_record_view(request, current_user, db)
