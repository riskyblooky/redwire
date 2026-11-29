"""Site settings, plugins and API-token administration are gated on group
permissions, not role names: manage_site_settings (peer review, scoring, AI
settings), manage_stats_pages (stats scope), manage_plugins and
api_token_manage. Admins pass all of them. Read-only admins read but never
write. A delegated api_token_manage holder can't mint or revoke tokens for an
account that holds more than they do."""

from __future__ import annotations

import pytest

from tests.test_security_center import _grant


@pytest.fixture
def as_user(db_session, make_user, authenticate_as):
    async def _as(role="operator", *perms):
        u = await make_user(role=role)
        if perms:
            await _grant(db_session, u, *perms)
            await db_session.commit()
        authenticate_as(u)
        return u
    return _as


READS = [
    ("manage_site_settings", "/admin/settings/peer-review"),
    ("manage_site_settings", "/admin/settings/scoring"),
    ("manage_site_settings", "/ai/settings"),
    ("manage_stats_pages", "/admin/settings/stats-scope-mode"),
    ("manage_plugins", "/plugins/"),
    ("api_token_manage", "/admin/api-tokens"),
]


@pytest.mark.parametrize("perm,path", READS)
async def test_reads_follow_the_permission(client, as_user, perm, path):
    await as_user("team_lead")
    assert (await client.get(path)).status_code == 403, "a role name no longer opens it"
    await as_user("read_only_admin")
    assert (await client.get(path)).status_code == 200, "read-only admins still read"
    await as_user("operator", perm)
    assert (await client.get(path)).status_code == 200, "a group grant opens it"
    await as_user("admin")
    assert (await client.get(path)).status_code == 200


async def test_writes_need_the_permission(client, as_user):
    for role in ("read_only_admin", "team_lead"):
        await as_user(role)
        # The gate runs before body validation, so an empty body still 403s.
        assert (await client.put("/admin/settings/peer-review", json={})).status_code == 403, role
        assert (await client.post("/ai/fetch-models", json={})).status_code == 403, role
        assert (await client.put("/plugins/none/toggle", json={"enabled": True})).status_code == 403, role
    await as_user("operator", "manage_site_settings")
    body = (await client.get("/admin/settings/peer-review")).json()
    assert (await client.put("/admin/settings/peer-review", json=body)).status_code == 200
    await as_user("operator", "manage_plugins")
    assert (await client.put("/plugins/none/toggle", json={"enabled": True})).status_code == 404, \
        "past the gate: the plugin doesn't exist"


async def test_delegated_token_manager_ceiling(client, db_session, make_user, as_user):
    operator = await make_user()
    admin = await make_user(role="admin")
    await as_user("operator", "api_token_manage")
    r = await client.post("/admin/api-tokens", json={"name": "svc", "user_id": operator.id})
    assert r.status_code == 201, r.text
    op_token = r.json()["id"]
    assert (await client.post("/admin/api-tokens", json={"name": "svc", "user_id": admin.id})).status_code == 403, \
        "minting for an admin would hand over the admin account"

    await as_user("admin")
    admin_token = (await client.post("/admin/api-tokens", json={"name": "svc", "user_id": admin.id})).json()["id"]

    await as_user("operator", "api_token_manage")
    assert (await client.delete(f"/admin/api-tokens/{admin_token}")).status_code == 403
    assert (await client.delete(f"/admin/api-tokens/{op_token}")).status_code in (200, 204)

    await as_user("read_only_admin")
    assert (await client.post("/admin/api-tokens", json={"name": "svc", "user_id": operator.id})).status_code == 403


async def test_plugin_settings_read_like_the_plugin_list(client, as_user):
    # Secrets come back masked, so the read follows the list's gate: the
    # gate runs before the lookup, and a missing plugin is a 404 past it.
    await as_user("operator")
    assert (await client.get("/plugins/none/settings")).status_code == 403
    for role, perm in (("read_only_admin", None), ("operator", "manage_plugins")):
        await as_user(role, *([perm] if perm else []))
        assert (await client.get("/plugins/none/settings")).status_code == 404, role
