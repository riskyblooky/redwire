"""The acting user has one shape on every response model: ``<role>`` (the
id) with ``<role>_username``, ``<role>_full_name`` and ``<role>_profile_photo``
(schemas.user_ref). Collapsed names (``author_name``, ``user_name``,
``actor_name``, ``resolver_name``) and partial sets are gone."""

from __future__ import annotations
import typing
from fastapi.routing import APIRoute
from pydantic import BaseModel
from tests.factories import _make_engagement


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


async def test_every_actor_comes_with_a_name(client, db_session, make_user, authenticate_as):
    """utils.user_refs fills <role>_username / _full_name on any response
    that declares the role, single records and lists alike."""
    from models.engagement import Engagement
    author = await make_user()
    eng = await _make_engagement(db_session)
    await db_session.execute(Engagement.__table__.update().where(Engagement.id == eng.id)
                             .values(created_by=author.id, updated_by=author.id))
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))
    one = (await client.get(f"/engagements/{eng.id}")).json()
    assert one["created_by_username"] == author.username and one["updated_by_username"] == author.username
    listed = (await client.get("/engagements", params={"q": eng.name})).json()["items"]
    assert [e["created_by_username"] for e in listed if e["id"] == eng.id] == [author.username]


def test_actor_ids_never_ship_without_name_fields():
    import main
    from fastapi.routing import APIRoute
    from utils.user_refs import _models_in
    roles = {"created_by", "updated_by", "published_by", "remediated_by", "deleted_by", "pinned_by",
             "granted_by", "resolved_by", "cleaned_by", "reviewed_by", "owner"}
    bare = set()
    for r in main.app.routes:
        if isinstance(r, APIRoute) and r.response_model is not None:
            for m in _models_in(r.response_model, set()):
                bare |= {f"{m.__name__}.{n}" for n in m.model_fields if n in roles and f"{n}_username" not in m.model_fields}
    assert not bare, sorted(bare)
