"""Exporting an engagement needs the export_engagement global permission AND
every view permission on that engagement, since the archive is all of it,
vault plaintexts included. Admins pass. Team leads pass the view half by
role but need the permission from a group (the 1.9.5 migration puts the
upgrade's team leads in one). Read-only admins never export, as it's a write."""

from __future__ import annotations

import pytest

from models.permission import ENGAGEMENT_PERMISSIONS
from auth.rbac import is_read_permission
from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role
from tests.test_security_center import _grant

VIEWS = [p.value for p in ENGAGEMENT_PERMISSIONS if is_read_permission(p)]


@pytest.mark.parametrize("path", ["/export/preview", "/export"])
async def test_export_gate(client, db_session, make_user, authenticate_as, path):
    e = await _make_engagement(db_session)
    url = f"/engagements/{e.id}{path}"

    async def status(user):
        authenticate_as(user)
        return (await client.get(url)).status_code

    assert await status(await make_user(role="admin")) == 200
    assert await status(await make_user(role="read_only_admin")) == 403
    assert await status(await make_user(role="team_lead")) == 403, "the role alone no longer exports"

    lead = await make_user(role="team_lead")
    await _grant(db_session, lead, "export_engagement")
    await db_session.commit()
    assert await status(lead) == 200, "team leads see every engagement, so the grant is enough"

    # A member holding the permission but not vault_view can't use export to read the vault.
    partial = await make_user()
    await _grant(db_session, partial, "export_engagement")
    await _assign(db_session, partial, e, await _make_engagement_role(db_session, [v for v in VIEWS if v != "vault_view"]))
    await db_session.commit()
    authenticate_as(partial)
    r = await client.get(url)
    assert r.status_code == 403 and "vault_view" in r.text

    full = await make_user()
    await _grant(db_session, full, "export_engagement")
    await _assign(db_session, full, e, await _make_engagement_role(db_session, VIEWS))
    await db_session.commit()
    assert await status(full) == 200
