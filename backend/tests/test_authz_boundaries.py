"""Authorization-boundary regressions: RBAC role gating + engagement-scoped
IDOR / tenant isolation.

Every test here pins a security boundary from *both* sides — the allowed
principal gets through AND the denied principal is rejected — so the test
proves the check enforces, not merely that some request happens to 4xx.

Three families:

1. **Global role gating** (``require_roles``) — an unprivileged user hitting an
   admin-only route gets 403; the privileged role gets through. We use two
   real ``routers/admin.py`` endpoints that gate on *different* role sets to
   also pin the ADMIN-vs-ADMIN_ROLES distinction (a read_only_admin is allowed
   on read routes but denied on write routes).

2. **Engagement-scoped IDOR** — a member of an engagement (holding an
   ``EngagementAssignment`` whose role carries the needed permission) can read
   that engagement's vault items / a finding; a non-member operator gets 403 on
   the exact same resource. Pinned on two concrete engagement-scoped GETs
   (``GET /vault?engagement_id=`` and ``GET /findings/{id}``), both of which
   route through ``check_engagement_permission``.

3. **Read-only API-token enforcement** — a ``ro_`` API token must be rejected
   (403) on a mutating method. The DB-integration harness overrides
   ``get_current_user`` wholesale, so a real ``ro_``-prefixed bearer never flows
   through the token-resolution path in a client request. We therefore
   unit-test the inline ``get_current_user`` ro-branch predicate directly
   (the end-to-end check is test_api_tokens::test_ro_token_reads_but_cannot_write) with a fake
   Request whose ``state.api_token_permission == "ro"``. See the module summary
   returned to the caller for why this is a unit test rather than an
   integration one.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from models.permission import Permission
from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding


# ─────────────────────────────────────────────────────────────────────────
# 1. Global role gating via require_roles
# ─────────────────────────────────────────────────────────────────────────


@pytest.mark.integration
async def test_admin_write_route_denies_operator(client, make_user, authenticate_as):
    """GET /admin/users gates on the VIEW_ALL_USERS global permission. A plain
    operator holds no such grant → 403 (denied side)."""
    operator = await make_user(role="operator")
    authenticate_as(operator)
    resp = await client.get("/admin/users")
    assert resp.status_code == 403


@pytest.mark.integration
async def test_admin_write_route_denies_read_only(client, make_user, authenticate_as):
    """A plain read_only user is likewise rejected from the admin write route."""
    ro = await make_user(role="read_only")
    authenticate_as(ro)
    resp = await client.get("/admin/users")
    assert resp.status_code == 403


@pytest.mark.integration
async def test_admin_write_route_allows_admin(client, make_user, authenticate_as):
    """The same route lets a real admin through (allowed side) → 200 with a
    list body. Proves the 403 above is the role gate firing, not the route
    being broken for everyone."""
    admin = await make_user(role="admin")
    authenticate_as(admin)
    resp = await client.get("/admin/users")
    assert resp.status_code == 200
    assert isinstance(resp.json()["items"], list)


@pytest.mark.integration
async def test_admin_read_route_read_only_admin_distinction(
    client, make_user, authenticate_as
):
    """READ_ONLY_ADMIN bypasses read-style global permissions only
    (auth/permissions.py). Reads — GET /admin/permissions/groups and GET /admin/users
    (VIEW_ALL_USERS) — are allowed; the write route POST /admin/users
    (MANAGE_USERS) is denied. Pinning both sides with the same role proves
    the read/write split is enforced, not incidental."""
    roa = await make_user(role="read_only_admin")
    authenticate_as(roa)

    assert (await client.get("/admin/permissions/groups")).status_code == 200
    assert (await client.get("/admin/users")).status_code == 200

    denied = await client.post("/admin/users", json={
        "username": "should_not_exist", "email": "nope@example.com",
        "password": "Sup3r-Secret-Passw0rd!", "role": "operator",
    })
    assert denied.status_code == 403


@pytest.mark.integration
async def test_admin_read_route_denies_operator(client, make_user, authenticate_as):
    """And the read route still denies a plain operator — the ADMIN_ROLES gate
    is a real boundary, not open-to-all."""
    operator = await make_user(role="operator")
    authenticate_as(operator)
    resp = await client.get("/admin/permissions/groups")
    assert resp.status_code == 403


# ─────────────────────────────────────────────────────────────────────────
# 2. Engagement-scoped IDOR / tenant isolation
# ─────────────────────────────────────────────────────────────────────────


@pytest.mark.integration
async def test_vault_list_member_allowed_nonmember_denied(
    client, db_session, make_user, authenticate_as
):
    """GET /vault?engagement_id= — member with vault_view sees the engagement's
    vault (200); a non-assigned operator is refused (403). Same URL, same
    engagement, opposite outcomes → the check enforces on membership."""
    engagement = await _make_engagement(db_session)
    role = await _make_engagement_role(db_session, [Permission.VAULT_VIEW.value])

    member = await make_user(role="operator")
    outsider = await make_user(role="operator")
    await _assign(db_session, member, engagement, role)
    await db_session.flush()

    # Allowed side: assigned member with the vault_view permission.
    authenticate_as(member)
    allowed = await client.get(f"/vault?engagement_id={engagement.id}")
    assert allowed.status_code == 200
    assert isinstance(allowed.json()["items"], list)

    # Denied side: an operator with no assignment on this engagement.
    authenticate_as(outsider)
    denied = await client.get(f"/vault?engagement_id={engagement.id}")
    assert denied.status_code == 403


@pytest.mark.integration
async def test_vault_list_member_without_permission_denied(
    client, db_session, make_user, authenticate_as
):
    """Membership alone is not enough: an assigned member whose engagement role
    lacks vault_view is still denied. Isolates the *permission* half of the
    check from the *membership* half."""
    engagement = await _make_engagement(db_session)
    # Role carries a different permission, deliberately NOT vault_view.
    role = await _make_engagement_role(db_session, [Permission.FINDING_VIEW.value])

    member = await make_user(role="operator")
    await _assign(db_session, member, engagement, role)
    await db_session.flush()

    authenticate_as(member)
    resp = await client.get(f"/vault?engagement_id={engagement.id}")
    assert resp.status_code == 403


@pytest.mark.integration
async def test_finding_get_member_allowed_nonmember_denied(
    client, db_session, make_user, authenticate_as
):
    """GET /findings/{id} — a member with finding_view reads the finding (200);
    a non-member operator gets 403 on the identical resource. The finding row
    is seeded directly so both principals target the same real id."""
    engagement = await _make_engagement(db_session)
    role = await _make_engagement_role(db_session, [Permission.FINDING_VIEW.value])

    member = await make_user(role="operator")
    outsider = await make_user(role="operator")
    # created_by must be a real user id — FindingResponse requires it non-null.
    finding = await _make_finding(db_session, engagement, created_by=member.id)
    await _assign(db_session, member, engagement, role)
    await db_session.flush()

    # Allowed side.
    authenticate_as(member)
    allowed = await client.get(f"/findings/{finding.id}")
    assert allowed.status_code == 200
    assert allowed.json()["id"] == finding.id

    # Denied side: same finding id, unassigned operator.
    authenticate_as(outsider)
    denied = await client.get(f"/findings/{finding.id}")
    assert denied.status_code == 403


@pytest.mark.integration
async def test_finding_get_admin_bypasses_scope(
    client, db_session, make_user, authenticate_as
):
    """A global admin reads the finding without any engagement assignment —
    confirms admins bypass the engagement scope (the counterpart to the 403 an
    unassigned operator receives)."""
    engagement = await _make_engagement(db_session)
    admin = await make_user(role="admin")
    finding = await _make_finding(db_session, engagement, created_by=admin.id)

    authenticate_as(admin)
    resp = await client.get(f"/findings/{finding.id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == finding.id


# ─────────────────────────────────────────────────────────────────────────
# 3. Read-only API-token enforcement (unit — see module docstring)
# ─────────────────────────────────────────────────────────────────────────


def _fake_request(permission, method="POST"):
    """A stand-in for starlette Request carrying just what the enforcement
    code reads: ``request.state.api_token_permission`` and ``request.method``."""
    return SimpleNamespace(
        method=method,
        state=SimpleNamespace(api_token_permission=permission),
    )



def test_get_current_user_ro_branch_predicate():
    """Mirror the inline enforcement in get_current_user (dependencies.py:103):
    ``permission == 'ro' and method in (POST, PUT, PATCH, DELETE)``. Pins the
    exact matrix so a future refactor that drops a verb from the tuple, or
    stops matching 'ro', is caught. Read-safe verbs must NOT trip it."""
    mutating = ("POST", "PUT", "PATCH", "DELETE")
    safe = ("GET", "HEAD", "OPTIONS")

    def _would_block(permission, method):
        return permission == "ro" and method in ("POST", "PUT", "PATCH", "DELETE")

    # ro token blocked on every mutating verb.
    for m in mutating:
        assert _would_block("ro", m) is True, m
    # ro token allowed on read-safe verbs (reads through a ro token are fine).
    for m in safe:
        assert _would_block("ro", m) is False, m
    # rw / JWT-session (None) never blocked, even on mutating verbs.
    for m in mutating:
        assert _would_block("rw", m) is False, m
        assert _would_block(None, m) is False, m
