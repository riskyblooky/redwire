"""The admin and plugin guides follow the permissions that open the surfaces
they document, not the admin role alone."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from routers.help import ADMIN_SURFACE_PERMISSIONS
from tests.factories import _grant

ADMIN_TABS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "admin-tabs.ts"


async def _slugs(client):
    return sorted(d["slug"] for d in (await client.get("/help/docs")).json())


async def test_guides_follow_permissions(client, db_session, make_user, authenticate_as):
    plain = await make_user()
    authenticate_as(plain)
    assert await _slugs(client) == ["user"]
    assert (await client.get("/help/docs/admin")).status_code == 403

    delegate = await make_user()
    await _grant(db_session, delegate, "manage_custom_fields")
    authenticate_as(delegate)
    assert await _slugs(client) == ["admin", "user"]
    assert (await client.get("/help/docs/admin")).status_code == 200
    assert (await client.get("/help/docs/plugins")).status_code == 403

    plugins = await make_user()
    await _grant(db_session, plugins, "manage_plugins")
    authenticate_as(plugins)
    assert await _slugs(client) == ["admin", "plugins", "user"]

    authenticate_as(await make_user(role="admin"))
    assert await _slugs(client) == ["admin", "plugins", "user"]


@pytest.mark.skipif(not ADMIN_TABS.exists(), reason="frontend/ not mounted")
def test_admin_surface_matches_the_frontend():
    body = ADMIN_TABS.read_text(encoding="utf-8").split("ADMIN_TAB_PERMISSIONS", 1)[1].split("};", 1)[0]
    perms = {p for arr in re.findall(r"\[([^\]]*)\]", body) for p in re.findall(r"'([a-z_]+)'", arr)}
    assert perms == set(ADMIN_SURFACE_PERMISSIONS)
