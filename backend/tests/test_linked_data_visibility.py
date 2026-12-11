"""Another record's data reaches the caller only under that record's own view
permission. A member who can view findings but not vault items or test cases
sees the finding, but not the linked vault item's name or the test case:
not in the attack graph, the chain links, the finding's embedded links, the
AI stats or the intel/infra link lookups. (The activity feed already worked
this way; see test_discussion_events.)"""

from __future__ import annotations

import uuid

import pytest

from tests.factories import _assign, _make_engagement, _make_engagement_role, _make_finding

SECRET_VAULT = "ZZvault-name"
SECRET_TC = "ZZtestcase-title"


@pytest.fixture
async def world(db_session, make_user):
    from models.associations import VaultItemFinding
    from models.chain_link import ChainLink
    from models.testcase import TestCase
    from models.vault import VaultItem
    eng = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng, title="Visible finding")
    vault = VaultItem(id=str(uuid.uuid4()), engagement_id=eng.id, name=SECRET_VAULT, item_type="CREDENTIAL")
    tc = TestCase(id=str(uuid.uuid4()), engagement_id=eng.id, title=SECRET_TC, category="Recon", description="d")
    db_session.add_all([vault, tc])
    await db_session.flush()
    db_session.add_all([
        VaultItemFinding(vault_item_id=vault.id, finding_id=finding.id),
        ChainLink(id=str(uuid.uuid4()), engagement_id=eng.id, source_type="vault_item", source_id=vault.id,
                  target_type="finding", target_id=finding.id, relation="led_to"),
        ChainLink(id=str(uuid.uuid4()), engagement_id=eng.id, source_type="testcase", source_id=tc.id,
                  target_type="finding", target_id=finding.id, relation="led_to"),
    ])
    member, full = await make_user(), await make_user()
    await _assign(db_session, member, eng, await _make_engagement_role(
        db_session, ["engagement_view", "engagement_edit", "finding_view"]))
    await _assign(db_session, full, eng, await _make_engagement_role(
        db_session, ["engagement_view", "engagement_edit", "finding_view", "vault_view", "testcase_view"]))
    await db_session.commit()
    return eng, finding, vault, tc, member, full


async def test_attack_graph_drops_hidden_nodes(client, authenticate_as, world):
    eng, finding, vault, tc, member, full = world
    authenticate_as(member)
    body = (await client.get(f"/engagements/{eng.id}/attack-graph")).json()
    types = {n["type"] for n in body["nodes"]}
    assert "finding" in types and not types & {"vault_item", "testcase"}
    ids = {n["id"] for n in body["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in body["edges"])
    authenticate_as(full)
    assert {"vault_item", "testcase"} <= {n["type"] for n in (await client.get(
        f"/engagements/{eng.id}/attack-graph")).json()["nodes"]}


async def test_chain_links_follow_each_endpoint(client, authenticate_as, world):
    eng, finding, vault, tc, member, full = world
    authenticate_as(member)
    r = await client.get(f"/engagements/{eng.id}/chain-links")
    assert r.status_code == 200 and r.json() == [], "both edges touch a hidden type"
    r = await client.get(f"/engagements/{eng.id}/chain-links/for/finding/{finding.id}")
    assert SECRET_VAULT not in r.text and SECRET_TC not in r.text and vault.id not in r.text
    assert (await client.get(f"/engagements/{eng.id}/chain-links/for/vault_item/{vault.id}")).status_code == 404
    r = await client.post(f"/engagements/{eng.id}/chain-links", json={
        "source_type": "finding", "source_id": finding.id, "target_type": "vault_item", "target_id": vault.id})
    assert r.status_code == 404, "the response would echo the vault item's name"

    authenticate_as(full)
    assert len((await client.get(f"/engagements/{eng.id}/chain-links")).json()) == 2


async def test_embedded_links_follow_their_view_permission(client, authenticate_as, world):
    eng, finding, vault, tc, member, full = world
    authenticate_as(member)
    r = await client.get(f"/findings/{finding.id}")
    assert r.status_code == 200 and r.json()["vault_items"] == [] and SECRET_VAULT not in r.text
    r = await client.get("/findings", params={"engagement_id": eng.id})
    assert SECRET_VAULT not in r.text
    authenticate_as(full)
    assert [v["name"] for v in (await client.get(f"/findings/{finding.id}")).json()["vault_items"]] == [SECRET_VAULT]


async def test_ai_engagement_stats_count_only_viewable_types(client, authenticate_as, world):
    eng, finding, vault, tc, member, full = world

    async def counts(user):
        authenticate_as(user)
        r = await client.post("/ai/mcp/call-tool", json={
            "tool_name": "get_engagement_stats", "arguments": {"engagement_id": eng.id}})
        assert r.status_code == 200, r.text
        return set(r.json()["result"]["counts"])
    assert {"testcases", "vault_items"}.isdisjoint(await counts(member))
    assert {"findings", "testcases"} <= await counts(full)


async def test_by_entity_needs_the_record(client, db_session, make_user, authenticate_as, world):
    from models.associations import IntelItemFinding
    from models.intel_item import IntelItem
    from tests.factories import _grant
    eng, finding, vault, tc, member, full = world
    intel = IntelItem(id=str(uuid.uuid4()), title="Shared intel")
    db_session.add(intel)
    await db_session.flush()
    db_session.add(IntelItemFinding(intel_item_id=intel.id, finding_id=finding.id))
    outsider = await make_user()
    await _grant(db_session, outsider, "intel_view", "infra_view")
    await _grant(db_session, member, "intel_view")
    await db_session.commit()
    params = {"entity_type": "finding", "entity_id": finding.id}

    authenticate_as(outsider)
    for kind in ("intel", "infra"):
        r = await client.get(f"/{kind}/by-entity", params=params)
        assert r.status_code == 200 and r.json() == [], kind
    authenticate_as(member)
    assert [i["id"] for i in (await client.get("/intel/by-entity", params=params)).json()] == [intel.id]



async def test_list_envelope_rows_are_converted_and_stripped(monkeypatch):
    """Lists answer {items, total}. hide_unviewable_links converts the
    envelope's rows too: the strip leaves ORM objects alone, so an ORM row
    inside a dict would otherwise reach the client with its links intact."""
    from types import SimpleNamespace
    from pydantic import BaseModel, ConfigDict
    from utils import link_visibility

    class Row(BaseModel):
        model_config = ConfigDict(from_attributes=True)
        engagement_id: str
        vault_items: list[str] = []

    async def none_viewable(user, engagement_id, db):
        return {"finding"}
    monkeypatch.setattr(link_visibility, "viewable_types", none_viewable)

    @link_visibility.hide_unviewable_links(Row)
    async def endpoint(current_user=None, db=None):
        return {"items": [SimpleNamespace(engagement_id="e1", vault_items=[SECRET_VAULT])], "total": 1}

    out = await endpoint(current_user=object(), db=object())
    assert out["total"] == 1 and isinstance(out["items"][0], Row) and out["items"][0].vault_items == []


async def test_link_routes_need_view_of_the_far_record(client, db_session, make_user, authenticate_as, world):
    """Linking or unlinking needs edit on the route's record and view of the
    record on the other side; without view it's the other record's 404, the
    same answer as for an id that doesn't exist."""
    from models.asset import Asset
    eng, finding, vault, tc, member, full = world
    asset = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="dc01", asset_type="Host", identifier="10.0.0.9")
    db_session.add(asset)
    editor = await make_user()
    await _assign(db_session, editor, eng, await _make_engagement_role(
        db_session, ["engagement_view", "asset_view", "asset_edit_any", "finding_view"]))
    await db_session.commit()
    authenticate_as(editor)
    for path, other in ((f"/assets/{asset.id}/vault-items/{vault.id}", "Vault item"),
                        (f"/assets/{asset.id}/testcases/{tc.id}", "Test case"),
                        (f"/assets/{asset.id}/vault-items/{uuid.uuid4()}", "Vault item")):
        r = await client.post(path)
        assert r.status_code == 404 and r.json()["detail"] == f"{other} not found", (path, r.text)
        assert (await client.delete(path)).status_code == 404
    assert (await client.post(f"/assets/{asset.id}/findings/{finding.id}")).status_code == 204
    assert (await client.delete(f"/assets/{asset.id}/findings/{finding.id}")).status_code == 204


async def test_global_item_links_need_view_of_the_record(client, db_session, make_user, authenticate_as, world):
    """Infra and intel items are global; linking one to (or unlinking it
    from) a record needs view of that record: 404 otherwise."""
    from models.infra_item import InfraItem
    from models.intel_item import IntelItem
    from tests.factories import _grant
    eng, finding, vault, tc, member, full = world
    infra = InfraItem(id=str(uuid.uuid4()), name="redirector", infra_type="OTHER")
    intel = IntelItem(id=str(uuid.uuid4()), title="CVE note")
    db_session.add_all([infra, intel])
    outsider = await make_user()
    await _grant(db_session, outsider, "infra_view", "infra_edit", "intel_view", "intel_edit")
    await _grant(db_session, member, "infra_view", "infra_edit", "intel_view", "intel_edit")
    await db_session.commit()
    for base in (f"/infra/items/{infra.id}/links", f"/intel/items/{intel.id}/links"):
        authenticate_as(outsider)
        for method in (client.post, client.delete):
            r = await method(f"{base}/finding/{finding.id}")
            assert r.status_code == 404 and r.json()["detail"] == "Finding not found", (base, r.text)
        authenticate_as(member)
        assert (await client.post(f"{base}/finding/{finding.id}")).status_code == 204
        assert (await client.post(f"{base}/testcase/{tc.id}")).status_code == 404  # member lacks testcase_view
        authenticate_as(outsider)
        assert (await client.delete(f"{base}/finding/{finding.id}")).status_code == 404, "can't strip it either"


async def test_activity_of_an_unseen_engagement_is_refused(client, make_user, authenticate_as, world):
    eng, finding, vault, tc, member, full = world
    authenticate_as(await make_user())
    for path in ("/discussions/activity", "/discussions/activity/feed"):
        r = await client.get(path, params={"engagement_id": eng.id})
        assert r.status_code == 403 and "engagement_view" in r.json()["detail"], (path, r.text)
    authenticate_as(member)
    assert (await client.get("/discussions/activity/feed", params={"engagement_id": eng.id})).status_code == 200


async def test_note_link_routes_need_view_of_the_far_record(client, db_session, make_user, authenticate_as, world):
    """Notes follow the same rule as every other engagement record: editing
    the note isn't enough to link a vault item or test case you can't see."""
    from models.note import Note
    eng, finding, vault, tc, member, full = world
    editor = await make_user()
    note = Note(id=str(uuid.uuid4()), engagement_id=eng.id, title="n", content="", created_by=editor.id)
    db_session.add(note)
    await _assign(db_session, editor, eng, await _make_engagement_role(
        db_session, ["engagement_view", "note_view", "note_edit", "finding_view"]))
    await db_session.commit()
    authenticate_as(editor)
    for path, other in ((f"/notes/{note.id}/vault-items/{vault.id}", "Vault item"),
                        (f"/notes/{note.id}/testcases/{tc.id}", "Test case")):
        r = await client.post(path)
        assert r.status_code == 404 and r.json()["detail"] == f"{other} not found", (path, r.text)
        assert (await client.delete(path)).status_code == 404
    assert (await client.post(f"/notes/{note.id}/findings/{finding.id}")).status_code == 204


def test_every_engagement_link_route_checks_the_far_record():
    """Each /{record}/<collection>/{other_id} link route on an engagement
    record carries linked_record_view (infra / intel links are global items
    and check can_view_record in the handler; chain links check both ends)."""
    import main
    from utils.link_visibility import _LINK_TARGETS, linked_record_view
    missing = []
    for r in main.app.routes:
        path = getattr(r, "path", "")
        methods = getattr(r, "methods", set()) or set()
        last = path.rsplit("{", 1)[-1].rstrip("}") if path.endswith("}") else ""
        if not ({"POST", "DELETE"} & methods) or last not in _LINK_TARGETS or path.count("{") != 2:
            continue
        if path.startswith(("/infra", "/intel")):
            continue
        deps = [d.call for d in r.dependant.dependencies]
        if linked_record_view not in deps:
            missing.append(f"{sorted(methods)} {path}")
    assert not missing, missing
