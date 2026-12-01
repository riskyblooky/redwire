"""The UI gates on what the server says, never on role names: the user
payload carries the role's built-in access (computed from the same helpers
the API enforces), and the admin users / security accounts lists say per
row whether the caller may act on that account. manageable_user_ids is the
batched form of guard_user_admin_action's target check and must agree with
it for every actor / target pair."""

from __future__ import annotations

import itertools

import pytest
from fastapi import HTTPException

from auth.permissions import guard_user_admin_action, manageable_user_ids
from models.user import UserRole
from tests.test_security_center import _grant

ROLES = [r.value for r in UserRole]


async def test_user_payload_flags(client, make_user, authenticate_as):
    expect = {
        "admin": (True, True, True, True),
        "read_only_admin": (False, True, True, False),
        "team_lead": (False, False, True, True),
        "operator": (False, False, False, False),
        "read_only": (False, False, False, False),
    }
    assert set(expect) == set(ROLES), "a new role needs its flags decided here"
    for role, flags in expect.items():
        authenticate_as(await make_user(role=role))
        me = (await client.get("/auth/me")).json()
        got = tuple(me[k] for k in ("holds_every_global_permission", "reads_admin_settings",
                                    "sees_every_engagement", "writes_every_engagement"))
        assert got == flags, role


async def test_batch_ceiling_matches_the_guard(db_session, make_user):
    # Targets: every role bare, plus an operator holding a permission most
    # actors lack and one holding a permission the granted actor has.
    targets = [await make_user(role=r) for r in ROLES]
    strong = await make_user(role="operator")
    await _grant(db_session, strong, "manage_plugins")
    weak = await make_user(role="operator")
    await _grant(db_session, weak, "view_all_users")
    targets += [strong, weak]

    actors = [await make_user(role=r) for r in ROLES]
    granted = await make_user(role="team_lead")
    await _grant(db_session, granted, "manage_users", "view_all_users")
    actors.append(granted)

    for actor, target in itertools.product(actors, targets):
        try:
            await guard_user_admin_action(actor, db_session, target=target)
            allowed = True
        except HTTPException:
            allowed = False
        batch = target.id in await manageable_user_ids(actor, targets, db_session)
        assert batch == allowed, (actor.role, target.role, target.username)


@pytest.mark.parametrize("path,perm,rows", [
    ("/admin/users", "manage_users", lambda b: b["items"]),
    ("/admin/security/accounts", "manage_security_center", lambda b: b["users"]),
])
async def test_lists_say_which_rows_the_caller_can_manage(client, db_session, make_user, authenticate_as,
                                                         path, perm, rows):
    admin = await make_user(role="admin")
    op = await make_user(role="operator")
    mgr = await make_user(role="operator")
    await _grant(db_session, mgr, perm, "view_all_users", "view_security_center")
    viewer = await make_user(role="operator")
    await _grant(db_session, viewer, "view_all_users", "view_security_center")
    await db_session.commit()

    def flags(body):
        by_id = {u["id"]: u["can_manage"] for u in rows(body)}
        return by_id[admin.id], by_id[op.id]

    authenticate_as(mgr)
    assert flags((await client.get(path)).json()) == (False, True), "the ceiling keeps admins out"
    authenticate_as(viewer)
    assert flags((await client.get(path)).json()) == (False, False), "viewing isn't managing"
    authenticate_as(admin)
    assert flags((await client.get(path)).json()) == (True, True)


async def test_counts_only_what_the_caller_can_view(client, db_session, make_user, authenticate_as):
    from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role
    eng = await _make_engagement(db_session)
    member = await make_user(role="operator")
    await _assign(db_session, member, eng, await _make_engagement_role(db_session, ["engagement_view", "finding_view"]))
    await db_session.commit()
    authenticate_as(member)
    counts = (await client.get(f"/engagements/{eng.id}/counts")).json()
    assert set(counts) == {"findings", "findings_critical", "attack_techniques"}, counts
    authenticate_as(await make_user(role="team_lead"))
    assert {"vault", "assets", "cleanup_pending"} <= set((await client.get(f"/engagements/{eng.id}/counts")).json())
