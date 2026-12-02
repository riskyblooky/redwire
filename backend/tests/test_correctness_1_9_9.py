"""Correctness leftovers from the 1.9.9 review: unlinking a link that isn't
there, the note title cap matching its column, and the side effects (live
refresh, notifications) the sibling routes already had."""

from __future__ import annotations

import uuid

from tests.test_authz_boundaries import _make_engagement, _make_finding


def u():
    return str(uuid.uuid4())


async def test_unlinking_a_missing_link_is_404_everywhere(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.cleanup_artifact import CleanupArtifact
    from models.testcase import TestCase
    from models.vault import VaultItem
    eng = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng)
    vault = VaultItem(id=u(), engagement_id=eng.id, name="v", item_type="CREDENTIAL")
    cleanup = CleanupArtifact(id=u(), engagement_id=eng.id, title="c", artifact_type="FILE")
    tc = TestCase(id=u(), engagement_id=eng.id, title="t", category="Recon", description="d")
    asset = Asset(id=u(), engagement_id=eng.id, name="dc01", asset_type="Host", identifier="10.0.0.1")
    db_session.add_all([vault, cleanup, tc, asset])
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))
    for base in (f"/vault/{vault.id}", f"/cleanup-artifacts/{cleanup.id}"):
        for other in (f"findings/{finding.id}", f"testcases/{tc.id}", f"assets/{asset.id}"):
            r = await client.delete(f"{base}/{other}")
            assert r.status_code == 404 and r.json()["detail"] == "Link not found", (base, other, r.text)
            assert (await client.post(f"{base}/{other}")).status_code == 204
            assert (await client.delete(f"{base}/{other}")).status_code == 204


async def test_note_title_cap_matches_the_column(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    authenticate_as(await make_user(role="admin"))
    r = await client.post(f"/engagements/{eng.id}/notes", json={"title": "x" * 256})
    assert r.status_code == 422, r.text
    r = await client.post(f"/engagements/{eng.id}/notes", json={"title": "x" * 255})
    assert r.status_code == 201, r.text
    assert (await client.put(f"/notes/{r.json()['id']}", json={"title": "y" * 256})).status_code == 422


async def test_infra_link_and_vault_writes_nudge_open_pages(client, db_session, make_user, authenticate_as, monkeypatch):
    import routers.infra as infra
    from models.infra_item import InfraItem
    sent = []

    async def capture(resource, rid, payload, **kw):
        sent.append(payload.get("type"))
    from utils.collaboration import manager
    monkeypatch.setattr(manager, "broadcast_to_resource", capture)
    eng = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng)
    item = InfraItem(id=u(), name="redirector", infra_type="OTHER")
    db_session.add(item)
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))

    async def nudged(call):
        sent.clear()
        r = await call
        assert r.status_code < 300, r.text
        assert sent == ["infra_updated"], sent
        return r
    await nudged(client.post(f"/infra/items/{item.id}/links/finding/{finding.id}"))
    await nudged(client.delete(f"/infra/items/{item.id}/links/finding/{finding.id}"))
    vi = (await nudged(client.post(f"/infra/items/{item.id}/vault",
                                   json={"name": "ssh key", "item_type": "NOTE", "content": "x"}))).json()
    await nudged(client.put(f"/infra/items/{item.id}/vault/{vi['id']}", json={"name": "ssh key 2"}))
    await nudged(client.delete(f"/infra/items/{item.id}/vault/{vi['id']}"))


async def test_initial_team_is_notified_on_create(client, db_session, make_user, authenticate_as):
    from sqlalchemy import select
    from models.notification import Notification
    admin, teammate = await make_user(role="admin"), await make_user()
    authenticate_as(admin)
    r = await client.post("/engagements", json={"name": f"Op {u()[:8]}", "client_name": "ACME", "engagement_type": "PENTEST",
                                               "start_date": "2026-12-01T00:00:00", "assigned_user_ids": [teammate.id, admin.id]})
    assert r.status_code == 201, r.text
    rows = (await db_session.execute(select(Notification).where(
        Notification.engagement_id == r.json()["id"], Notification.event_type == "engagement_assigned"))).scalars().all()
    assert [n.user_id for n in rows] == [teammate.id]
    assert rows[0].link == f"/engagements/{r.json()['id']}"


def test_comment_and_automation_links_agree():
    from types import SimpleNamespace
    from routers.discussions import _comment_deep_link
    from utils.automation_engine import _build_resource_link
    cases = {
        ("finding", "f1"): "/findings/f1?engagementId=e1",
        ("testcase", "t1"): "/testcases/t1?engagementId=e1",
        ("asset", "a1"): "/assets/a1?engagementId=e1",
        ("note", "n1"): "/engagements/e1?tab=notes&noteId=n1",
        ("vault", "v1"): "/engagements/e1?tab=vault",
        ("cleanup_artifact", "c1"): "/engagements/e1?tab=cleanup",
        ("report_section", "s1"): "/engagements/e1?tab=reporting&sectionId=s1",
        ("evidence", "x1"): "/engagements/e1?tab=overview",
    }
    for (rt, rid), want in cases.items():
        assert _build_resource_link({"resource_type": rt, "resource_id": rid, "engagement_id": "e1"}) == want, rt
        thread = SimpleNamespace(resource_type=rt, resource_id=rid, engagement_id="e1")
        assert _comment_deep_link(thread, "k") == want + ("&" if "?" in want else "?") + "commentId=k", rt
    assert _build_resource_link({"resource_type": "engagement", "resource_id": "e1"}) == "/engagements/e1?tab=overview"
    assert _build_resource_link({}) is None


async def test_reads_dont_reapply_input_limits(client, db_session, make_user, authenticate_as):
    """A stored value outside today's input limits (an empty description
    from an import, an over-long legacy text) still reads back: response
    models carry the fields, not the create-time checks."""
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    f.description = ""
    f.impact = "x" * 70000
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))
    r = await client.get(f"/findings/{f.id}")
    assert r.status_code == 200, r.text
    assert r.json()["description"] == "" and len(r.json()["impact"]) == 70000


def test_response_models_carry_no_input_limits():
    import main  # noqa: F401  (registers every schema)
    from fastapi.routing import APIRoute
    from pydantic import BaseModel
    limited = set()
    for r in main.app.routes:
        model = getattr(r, "response_model", None) if isinstance(r, APIRoute) else None
        model = getattr(model, "__args__", [model])[-1] if hasattr(model, "__args__") else model
        if isinstance(model, type) and issubclass(model, BaseModel) and model.__name__.endswith("Response"):
            for base in model.__mro__[1:]:
                if isinstance(base, type) and issubclass(base, BaseModel) and base.__name__.endswith(("Base", "Create")):
                    limited.add(f"{model.__name__}({base.__name__})")
    assert not limited, "inherit schemas.base.read_fields(Base) instead: " + ", ".join(sorted(limited))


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
