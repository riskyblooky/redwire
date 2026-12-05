"""Permission-resolution tests for ``auth/permissions.py``.

This module (distinct from ``auth/rbac.py``) resolves RBAC decisions from a
user's role, their group grants, and their engagement-role assignment. The
helpers all read from the DB via ``AsyncSession.execute``, so we drive them
with the shared ``FakeDb`` fake and queue the exact scalar shapes each query
pulls — mirroring the ``test_stats_scope`` house style.

Contracts pinned:
  * role short-circuits: ADMIN bypasses everything; TEAM_LEAD bypasses
    engagement perms; READ_ONLY_ADMIN bypasses *read* perms only, and write
    perms still fall through to the grant lookup.
  * the "is this even a global/engagement permission" gate returns False for
    a permission of the wrong class before any grant is honoured.
  * group grants (global) and engagement-role grants are consulted correctly.
  * ``VIEW_ALL_ENGAGEMENTS`` acts as a global override for the view-style
    engagement permissions.
  * ``can_modify_resource`` ownership-vs-edit_any logic.
  * ``get_user_engagement_permissions`` aggregation.
"""

from __future__ import annotations
import pytest
import uuid
from tests.conftest import FakeDb, FakeScalarResult, make_fake_user
from auth.permissions import _is_read_permission, has_global_permission
from models.permission import Permission
from models.engagement import Engagement


# ── _is_read_permission ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "perm",
    [Permission.VIEW_ALL_USERS, Permission.FINDING_VIEW, Permission.ENGAGEMENT_VIEW],
)
def test_is_read_permission_true_for_view_shaped(perm):
    assert _is_read_permission(perm) is True


@pytest.mark.parametrize(
    "perm",
    [Permission.MANAGE_USERS, Permission.FINDING_EDIT, Permission.FINDING_DELETE_ANY],
)
def test_is_read_permission_false_for_write_shaped(perm):
    assert _is_read_permission(perm) is False


# ── has_global_permission ─────────────────────────────────────────────────


async def test_admin_has_every_global_permission():
    # ADMIN returns True with no DB lookup — queue nothing.
    db = FakeDb([])
    assert await has_global_permission(make_fake_user("admin"), Permission.MANAGE_USERS, db) is True


async def test_read_only_admin_gets_read_global_perm():
    db = FakeDb([])
    assert (
        await has_global_permission(
            make_fake_user("read_only_admin"), Permission.VIEW_ALL_USERS, db
        )
        is True
    )


async def test_read_only_admin_denied_write_global_perm_without_group_grant():
    # Write perm → falls through to the group query, which returns no rows.
    db = FakeDb([FakeScalarResult(many=[])])
    assert (
        await has_global_permission(
            make_fake_user("read_only_admin"), Permission.MANAGE_USERS, db
        )
        is False
    )


async def test_non_global_permission_is_rejected():
    """An engagement-class permission passed to the global checker returns
    False before any group grant can apply."""
    db = FakeDb([FakeScalarResult(many=[["finding_view"]])])
    assert (
        await has_global_permission(
            make_fake_user("operator"), Permission.FINDING_VIEW, db
        )
        is False
    )


async def test_group_grant_confers_global_permission():
    db = FakeDb([FakeScalarResult(many=[["manage_users", "view_all_users"]])])
    assert (
        await has_global_permission(make_fake_user("operator"), Permission.MANAGE_USERS, db)
        is True
    )


async def test_group_without_grant_denies_global_permission():
    db = FakeDb([FakeScalarResult(many=[["view_all_users"]])])
    assert (
        await has_global_permission(make_fake_user("operator"), Permission.MANAGE_USERS, db)
        is False
    )


# has_engagement_permission / can_modify_resource were unused duplicates of
# auth.rbac's checks and are gone; tests/test_view_all_engagements.py covers
# the live path.


# get_user_engagement_permissions was a second engagement-permission engine;
# its set form is auth.rbac.engagement_permissions, covered (against
# has_engagement_perm) by tests/test_engagement_permissions_set.py.


async def _engagement(db, owner):
    eng = Engagement(id=str(uuid.uuid4()), name="Img Test", client_name="ACME",
                     engagement_type="external_pentest", created_by=owner.id)
    db.add(eng)
    await db.flush()
    return eng


async def test_can_view_engagement_three_tiers(db_session, make_user, monkeypatch):
    import auth.permissions as perms
    from auth.rbac import can_view_engagement

    admin = await make_user(role="admin", username=f"cv_ad_{uuid.uuid4().hex[:6]}")
    lead = await make_user(role="operator", username=f"cv_va_{uuid.uuid4().hex[:6]}")
    plain = await make_user(role="operator", username=f"cv_op_{uuid.uuid4().hex[:6]}")
    eng = await _engagement(db_session, admin)

    async def _global(user, permission, db):
        return user.id == lead.id
    monkeypatch.setattr(perms, "has_global_permission", _global)

    assert await can_view_engagement(admin.id, eng.id, db_session) is True
    assert await can_view_engagement(lead.id, eng.id, db_session) is True   # VIEW_ALL_ENGAGEMENTS
    assert await can_view_engagement(plain.id, eng.id, db_session) is False

    admin.is_active = False
    await db_session.flush()
    assert await can_view_engagement(admin.id, eng.id, db_session) is False
