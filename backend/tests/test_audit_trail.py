"""Audit-trail coverage: link, comment, port and catalogue writes."""

from __future__ import annotations
import uuid
from sqlalchemy import select
from tests.factories import _make_engagement, _make_finding


async def _actions(db, resource_id):
    from models.discussion import ActivityLog
    rows = (await db.execute(select(ActivityLog).where(ActivityLog.resource_id == resource_id))).scalars().all()
    return {(r.action, r.resource_type) for r in rows}


async def test_link_logs_from_the_finding_side(client, db_session, make_user, authenticate_as):
    from models.vault import VaultItem
    e = await _make_engagement(db_session)
    f = await _make_finding(db_session, e)
    v = VaultItem(id=str(uuid.uuid4()), engagement_id=e.id, name="svc creds", item_type="CREDENTIAL")
    db_session.add(v)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    assert (await client.post(f"/findings/{f.id}/vault-items/{v.id}")).status_code == 204
    assert (await client.delete(f"/findings/{f.id}/vault-items/{v.id}")).status_code == 204
    assert {("linked_vault_item", "finding"), ("unlinked_vault_item", "finding")} <= await _actions(db_session, f.id)


async def test_link_logs_from_the_vault_and_cleanup_sides(client, db_session, make_user, authenticate_as):
    """The vault and cleanup routes log through log_link_change too:
    ``linked_<other>`` on the record whose page the link was made from."""
    from models.vault import VaultItem
    from models.cleanup_artifact import CleanupArtifact
    e = await _make_engagement(db_session)
    f = await _make_finding(db_session, e)
    v = VaultItem(id=str(uuid.uuid4()), engagement_id=e.id, name="svc creds", item_type="CREDENTIAL")
    c = CleanupArtifact(id=str(uuid.uuid4()), engagement_id=e.id, title="dropped implant", artifact_type="FILE")
    db_session.add_all([v, c])
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    assert (await client.post(f"/vault/{v.id}/findings/{f.id}")).status_code == 204
    assert (await client.delete(f"/vault/{v.id}/findings/{f.id}")).status_code == 204
    assert (await client.post(f"/cleanup-artifacts/{c.id}/findings/{f.id}")).status_code == 204
    assert (await client.delete(f"/cleanup-artifacts/{c.id}/findings/{f.id}")).status_code == 204
    assert {("linked_finding", "vault_item"), ("unlinked_finding", "vault_item")} <= await _actions(db_session, v.id)
    assert {("linked_finding", "cleanup_artifact"), ("unlinked_finding", "cleanup_artifact")} <= await _actions(db_session, c.id)


async def test_comment_edit_resolve_delete_and_thread_delete_log(client, db_session, make_user, authenticate_as):
    from models.discussion import Comment, Thread
    e = await _make_engagement(db_session)
    admin = await make_user(role="admin")
    t = Thread(id=str(uuid.uuid4()), engagement_id=e.id, resource_type="finding", resource_id=str(uuid.uuid4()),
               title="Scope question", created_by=admin.id)
    db_session.add(t)
    await db_session.flush()
    c = Comment(id=str(uuid.uuid4()), thread_id=t.id, content="first", created_by=admin.id, is_resolvable=True)
    db_session.add(c)
    await db_session.commit()
    authenticate_as(admin)
    assert (await client.put(f"/discussions/comments/{c.id}", json={"content": "edited"})).status_code == 200
    assert (await client.post(f"/discussions/comments/{c.id}/resolve")).status_code == 200
    assert (await client.delete(f"/discussions/comments/{c.id}")).status_code == 204
    assert {("updated_comment", "comment"), ("resolved_comment", "comment"), ("deleted_comment", "comment")} \
        <= await _actions(db_session, c.id)
    assert (await client.delete(f"/discussions/threads/{t.id}")).status_code == 204
    assert ("deleted_thread", "thread") in await _actions(db_session, t.id)


async def test_port_changes_log(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    e = await _make_engagement(db_session)
    a = Asset(id=str(uuid.uuid4()), engagement_id=e.id, name="dc01", asset_type="HOST", identifier="10.0.0.1")
    db_session.add(a)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    r = await client.post(f"/assets/{a.id}/ports", json={"port_number": 445, "protocol": "TCP"})
    assert r.status_code == 201, r.text
    assert (await client.delete(f"/assets/{a.id}/ports/{r.json()['id']}")).status_code == 204
    assert {("added_port", "asset"), ("deleted_port", "asset")} <= await _actions(db_session, a.id)


def test_catalogue_writes_reach_the_admin_audit():
    from utils.security_events import is_audited_write as w
    for path in ("/clients", "/clients/x", "/infra/items", "/intel/items/x", "/intel/feeds", "/automations/x",
                 "/tags", "/dashboard/widgets/x", "/finding-templates/x/approve", "/testcase-templates", "/runbooks/x",
                 "/report-themes/x", "/report-layout-templates", "/skills/categories"):
        assert w("POST", path), path
    for path in ("/dashboard/layout", "/dashboard/widgets/query-preview", "/intel/feeds/refresh",
                 "/skills/users/me", "/testcase-templates/x/use", "/calendar/events"):
        assert not w("POST", path), path
    assert not w("GET", "/clients")
