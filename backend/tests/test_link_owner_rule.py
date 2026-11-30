"""Links and asset ports follow the owner-vs-ANY rule, like editing the record
itself: with X_edit alone you can change the links (and ports) of your own
assets, test cases and vault items only; someone else's need X_edit_any.
(Findings, cleanup artifacts and notes already did; see
test_finding_link_owner_gate and test_note_links.)"""

from __future__ import annotations

import uuid

import pytest

from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role, _make_finding


def _record(kind, eng_id, owner_id):
    from models.asset import Asset
    from models.testcase import TestCase
    from models.vault import VaultItem
    return {
        "assets": lambda: Asset(id=str(uuid.uuid4()), engagement_id=eng_id, name="a", asset_type="HOST",
                                identifier=f"10.0.0.{uuid.uuid4().int % 250}-{uuid.uuid4().hex[:6]}", created_by=owner_id),
        "testcases": lambda: TestCase(id=str(uuid.uuid4()), engagement_id=eng_id, title="t", category="Recon",
                                      description="d", created_by=owner_id),
        "vault": lambda: VaultItem(id=str(uuid.uuid4()), engagement_id=eng_id, name="v", item_type="CREDENTIAL",
                                   created_by=owner_id),
    }[kind]()


PERM = {"assets": "asset", "testcases": "testcase", "vault": "vault"}


@pytest.mark.parametrize("kind", ["assets", "testcases", "vault"])
async def test_edit_alone_cannot_relink_someone_elses_record(kind, client, db_session, make_user, authenticate_as):
    author, member, lead = await make_user(), await make_user(), await make_user()
    eng = await _make_engagement(db_session)
    p = PERM[kind]
    await _assign(db_session, member, eng, await _make_engagement_role(
        db_session, ["engagement_view", "finding_view", f"{p}_view", f"{p}_edit"]))
    await _assign(db_session, lead, eng, await _make_engagement_role(
        db_session, ["engagement_view", "finding_view", f"{p}_view", f"{p}_edit", f"{p}_edit_any"]))
    finding = await _make_finding(db_session, eng)
    theirs, mine = _record(kind, eng.id, author.id), _record(kind, eng.id, member.id)
    db_session.add_all([theirs, mine])
    await db_session.commit()

    authenticate_as(member)
    assert (await client.post(f"/{kind}/{theirs.id}/findings/{finding.id}")).status_code == 403
    assert (await client.delete(f"/{kind}/{theirs.id}/findings/{finding.id}")).status_code == 403
    assert (await client.post(f"/{kind}/{mine.id}/findings/{finding.id}")).status_code in (200, 201, 204)

    authenticate_as(lead)
    assert (await client.post(f"/{kind}/{theirs.id}/findings/{finding.id}")).status_code in (200, 201, 204), \
        f"{p}_edit_any reaches someone else's"


async def test_asset_ports_follow_the_owner_rule(client, db_session, make_user, authenticate_as):
    author, member = await make_user(), await make_user()
    eng = await _make_engagement(db_session)
    await _assign(db_session, member, eng, await _make_engagement_role(
        db_session, ["engagement_view", "asset_view", "asset_edit"]))
    theirs, mine = _record("assets", eng.id, author.id), _record("assets", eng.id, member.id)
    db_session.add_all([theirs, mine])
    await db_session.commit()
    authenticate_as(member)
    port = {"port_number": 443}
    assert (await client.post(f"/assets/{theirs.id}/ports", json=port)).status_code == 403
    assert (await client.post(f"/assets/{mine.id}/ports", json=port)).status_code == 201
