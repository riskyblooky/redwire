"""Fill the acting users' names on every response, in one place.

A response names a user by role as four flat fields (``schemas.user_ref``):
``created_by`` plus ``created_by_username`` / ``_full_name`` /
``_profile_photo``. Rather than every route looking the users up, ``install``
wraps each async route whose response model declares such a role: the
route's result is validated into its response model, then every role with
an id and no username is filled from one ``users`` query on the route's own
``db`` session. Names a route already set are left alone; a deleted user
keeps the id with empty names.
"""

from __future__ import annotations

import functools
from typing import Any

from pydantic import BaseModel, TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

_SUFFIX = "_username"


def _roles(model: type[BaseModel]) -> list[str]:
    fields = model.model_fields
    return [n[: -len(_SUFFIX)] for n in fields if n.endswith(_SUFFIX) and n[: -len(_SUFFIX)] in fields]


def _models_in(annotation: Any, seen: set) -> list[type[BaseModel]]:
    """Every model reachable from a type annotation (lists, unions, nesting)."""
    out = []
    stack = [annotation]
    while stack:
        a = stack.pop()
        if isinstance(a, type) and issubclass(a, BaseModel):
            if a in seen:
                continue
            seen.add(a)
            out.append(a)
            stack.extend(f.annotation for f in a.model_fields.values())
        else:
            stack.extend(getattr(a, "__args__", ()) or ())
    return out


def declares_refs(annotation: Any) -> bool:
    return any(_roles(m) for m in _models_in(annotation, set()))


async def fill_user_refs(db: AsyncSession, payload: Any) -> Any:
    """Fill missing ``<role>_*`` names on the models in ``payload`` (in place)."""
    pending: list[tuple[BaseModel, str, str]] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, BaseModel):
            for role in _roles(type(obj)):
                uid = getattr(obj, role, None)
                if isinstance(uid, str) and uid and getattr(obj, role + _SUFFIX, None) is None:
                    pending.append((obj, role, uid))
            for name in type(obj).model_fields:
                walk(getattr(obj, name, None))
        elif isinstance(obj, (list, tuple)):
            for item in obj:
                walk(item)
        elif isinstance(obj, dict):
            for value in obj.values():
                walk(value)

    walk(payload)
    if not pending:
        return payload
    from models.user import User
    ids = {uid for _, _, uid in pending}
    rows = (await db.execute(
        select(User.id, User.username, User.full_name, User.profile_photo).where(User.id.in_(ids)))).all()
    users = {r.id: r for r in rows}
    for obj, role, uid in pending:
        u = users.get(uid)
        if u is not None:
            setattr(obj, role + _SUFFIX, u.username)
            setattr(obj, role + "_full_name", u.full_name)
            setattr(obj, role + "_profile_photo", u.profile_photo)
    return payload


def install(app) -> int:
    """Wrap every async route whose response model declares a user role.
    Call once, after the routers are included. Returns how many it wrapped."""
    from fastapi.routing import APIRoute

    wrapped = 0
    for route in app.routes:
        if not isinstance(route, APIRoute) or route.response_model is None:
            continue
        if not route.dependant.is_coroutine_callable or not declares_refs(route.response_model):
            continue
        adapter = TypeAdapter(route.response_model)
        original = route.dependant.call

        @functools.wraps(original)
        async def call(*args, __original=original, __adapter=adapter, **kwargs):
            result = await __original(*args, **kwargs)
            db = next((v for v in kwargs.values() if isinstance(v, AsyncSession)), None)
            if db is None or result is None or isinstance(result, Response):
                return result
            content = __adapter.validate_python(result, from_attributes=True)
            return await fill_user_refs(db, content)

        route.dependant.call = call
        wrapped += 1
    return wrapped
