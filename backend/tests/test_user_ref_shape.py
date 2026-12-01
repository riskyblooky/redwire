"""The acting user has one shape on every response model: ``<role>`` (the
id) with ``<role>_username``, ``<role>_full_name`` and ``<role>_profile_photo``
(schemas.user_ref). Collapsed names (``author_name``, ``user_name``,
``actor_name``, ``resolver_name``) and partial sets are gone."""

from __future__ import annotations

import typing

from fastapi.routing import APIRoute
from pydantic import BaseModel

SUFFIXES = ("_username", "_full_name", "_profile_photo")
RETIRED = {"author_name", "author_profile_photo", "resolver_name", "user_name", "actor_name", "actor_id", "reviewer_id"}
# A record that *is* a user (or lists users) names its own fields; these
# models describe users rather than someone who acted on a record.
NOT_ACTING = {"UserSummary", "UserResponse", "AdminUserResponse", "InfraVaultAccessResponse", "UserPublic",
              "ArchivedUser"}  # ArchivedUser.local_*: the local account an archived user maps to


def _models():
    from main import app
    seen, out = set(), []

    def walk(tp):
        for arg in typing.get_args(tp):
            walk(arg)
        if isinstance(tp, type) and issubclass(tp, BaseModel) and tp not in seen:
            seen.add(tp)
            out.append(tp)
            for f in tp.model_fields.values():
                walk(f.annotation)
    for r in app.routes:
        if isinstance(r, APIRoute) and r.response_model is not None:
            walk(r.response_model)
    return out


def test_acting_user_fields_come_as_a_full_set():
    bad = []
    for m in _models():
        if m.__name__ in NOT_ACTING:
            continue
        fields = set(m.model_fields)
        if fields & RETIRED:
            bad.append(f"{m.__name__}: {sorted(fields & RETIRED)}")
        roles = {f[: -len(s)] for f in fields for s in SUFFIXES if f.endswith(s) and f != s.lstrip("_")}
        roles.discard("has")  # vault has_username: a flag, not a user
        for role in roles:
            missing = {role, *(role + s for s in SUFFIXES)} - fields
            if missing:
                bad.append(f"{m.__name__}.{role}: missing {sorted(missing)}")
    assert not bad, bad
