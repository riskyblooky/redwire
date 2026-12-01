"""Permission consistency fixes (1.9.8): the READ_ONLY role writes nothing,
group view-all sees every client, client grants don't list engagements that
refuse to open, the auditor reads manage-gated lists, one gate per token
revoke, the workflow bypass is a grantable permission, and an explicit
engagement the caller can't see is refused rather than answered empty."""

from __future__ import annotations

import uuid

from models.finding import FindingStatus
from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role, _make_finding


async def _grant(db, user, *perms):
    from models.group import Group, user_groups
    from models.permission import GroupPermissions
    g = Group(id=str(uuid.uuid4()), name=f"g_{uuid.uuid4().hex[:6]}")
    db.add(g)
    await db.flush()
    db.add(GroupPermissions(group_id=g.id, permissions=list(perms)))
    await db.execute(user_groups.insert().values(user_id=user.id, group_id=g.id))
    await db.flush()


async def _client(db, name="Acme"):
    from models.client import Client
    c = Client(id=str(uuid.uuid4()), name=f"{name} {uuid.uuid4().hex[:6]}")
    db.add(c)
    await db.flush()
    return c


async def test_read_only_role_cannot_write_even_with_an_operator_role(client, db_session, make_user, authenticate_as):
    e = await _make_engagement(db_session)
    f = await _make_finding(db_session, e)
    ro = await make_user(role="read_only")
    await _assign(db_session, ro, e, await _make_engagement_role(db_session, ["engagement_view", "finding_view", "finding_edit_any", "finding_create"]))
    await _grant(db_session, ro, "create_engagement")
    await db_session.commit()
    authenticate_as(ro)
    assert (await client.get(f"/findings/{f.id}")).status_code == 200
    r = await client.put(f"/findings/{f.id}", json={"title": "changed"})
    assert r.status_code == 403
    perms = (await client.get(f"/engagements/{e.id}/my-permissions")).json()
    assert "finding_view" in perms and "finding_edit_any" not in perms
    r = await client.post("/engagements", json={"name": "x", "client_name": "y", "engagement_type": "Red Team", "start_date": "2026-12-01T00:00:00"})
    assert r.status_code == 403


async def test_group_view_all_sees_every_client(client, db_session, make_user, authenticate_as):
    c = await _client(db_session)
    u = await make_user()
    await _grant(db_session, u, "view_all_engagements")
    await db_session.commit()
    authenticate_as(u)
    assert c.id in {row["id"] for row in (await client.get("/clients")).json()["items"]}
    assert (await client.get(f"/clients/{c.id}")).status_code == 200


async def test_client_grant_does_not_list_unopenable_engagements(client, db_session, make_user, authenticate_as):
    from models.associations import ClientUserAccess
    c = await _client(db_session)
    e = await _make_engagement(db_session, client_id=c.id)
    u = await make_user()
    db_session.add(ClientUserAccess(client_id=c.id, user_id=u.id))
    await db_session.commit()
    authenticate_as(u)
    assert (await client.get(f"/clients/{c.id}")).status_code == 200
    body = (await client.get("/engagements")).json()
    listed = {row["id"] for row in (body["items"] if isinstance(body, dict) else body)}
    assert e.id not in listed
    assert (await client.get(f"/engagements/{e.id}")).status_code == 403


async def test_auditor_reads_manage_gated_lists(client, db_session, make_user, authenticate_as):
    from models.finding_template import FindingTemplate
    from models.template_status import TemplateStatus
    c = await _client(db_session)
    author = await make_user()
    t = FindingTemplate(id=str(uuid.uuid4()), title="Submitted one", description="d", status=TemplateStatus.SUBMITTED, created_by=author.id)
    db_session.add(t)
    roa = await make_user(role="read_only_admin")
    await db_session.commit()
    authenticate_as(roa)
    assert (await client.get(f"/clients/{c.id}/access")).status_code == 200
    assert (await client.get(f"/finding-templates/{t.id}")).status_code == 200


async def test_security_center_revoke_needs_the_token_permission(client, db_session, make_user, authenticate_as):
    from models.api_token import ApiToken
    target = await make_user()
    tok = ApiToken(name="t", token_hash=uuid.uuid4().hex + uuid.uuid4().hex, token_prefix="rw_x", user_id=target.id)
    db_session.add(tok)
    sec = await make_user()
    await _grant(db_session, sec, "manage_security_center")
    await db_session.commit()
    authenticate_as(sec)
    r = await client.post(f"/admin/security/api-tokens/{tok.id}/revoke")
    assert r.status_code == 403 and "api_token_manage" in r.json()["detail"]
    await _grant(db_session, sec, "api_token_manage")
    await db_session.commit()
    assert (await client.post(f"/admin/security/api-tokens/{tok.id}/revoke")).status_code == 204


async def test_workflow_bypass_is_a_permission(client, db_session, make_user, authenticate_as):
    e = await _make_engagement(db_session)
    author = await make_user(role="team_lead")
    f = await _make_finding(db_session, e, created_by=author.id, status=FindingStatus.OPEN)
    await db_session.commit()
    authenticate_as(author)
    # The team-lead role alone no longer self-attests...
    r = await client.put(f"/findings/{f.id}", json={"status": "CLOSED"})
    assert r.status_code == 403
    # ...the permission does, for any role.
    await _grant(db_session, author, "override_engagement_workflow")
    await db_session.commit()
    r = await client.put(f"/findings/{f.id}", json={"status": "CLOSED"})
    assert r.status_code == 200, r.text


async def test_explicit_foreign_engagement_is_refused(client, db_session, make_user, authenticate_as):
    e = await _make_engagement(db_session)
    u = await make_user()
    await db_session.commit()
    authenticate_as(u)
    for path in ("/findings", "/findings/facets", "/assets", "/assets/facets", "/testcases", "/testcases/facets"):
        r = await client.get(path, params={"engagement_id": e.id})
        assert r.status_code == 403, (path, r.status_code)
    assert (await client.get(f"/engagements/{uuid.uuid4()}/my-permissions")).status_code == 404
