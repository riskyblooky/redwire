"""GET /engagements/{id}/asset-links: the findings and test cases linked to
each asset, {id, title}, each half under its list's view permission."""

from __future__ import annotations

import uuid

from models.associations import FindingAsset, TestCaseAsset
from models.asset import Asset
from models.testcase import TestCase
from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role, _make_finding


async def _seed(db):
    e = await _make_engagement(db)
    other = await _make_engagement(db)
    a = Asset(id=str(uuid.uuid4()), engagement_id=e.id, name="dc01", asset_type="Server", identifier="10.0.0.1")
    db.add(a)
    f = await _make_finding(db, e, title="SMB signing off")
    stray = await _make_finding(db, other, title="Other engagement")
    tc = TestCase(id=str(uuid.uuid4()), engagement_id=e.id, title="Relay SMB", category="Lateral", description="d")
    db.add(tc)
    await db.flush()
    db.add_all([FindingAsset(finding_id=f.id, asset_id=a.id), FindingAsset(finding_id=stray.id, asset_id=a.id),
                TestCaseAsset(testcase_id=tc.id, asset_id=a.id)])
    await db.commit()
    return e, a, f, tc


async def test_asset_links(client, db_session, make_user, authenticate_as):
    e, a, f, tc = await _seed(db_session)
    authenticate_as(await make_user(role="admin"))
    body = (await client.get(f"/engagements/{e.id}/asset-links")).json()
    assert body == {"finding": {a.id: [{"id": f.id, "title": "SMB signing off"}]},
                    "testcase": {a.id: [{"id": tc.id, "title": "Relay SMB"}]}}, "only this engagement's links"


async def test_asset_links_follow_view_permissions(client, db_session, make_user, authenticate_as):
    e, a, f, tc = await _seed(db_session)
    member = await make_user()
    await _assign(db_session, member, e, await _make_engagement_role(db_session, ["engagement_view", "testcase_view"]))
    await db_session.commit()
    authenticate_as(member)
    body = (await client.get(f"/engagements/{e.id}/asset-links")).json()
    assert body["finding"] == {} and list(body["testcase"]) == [a.id]
    outsider = await make_user()
    authenticate_as(outsider)
    assert (await client.get(f"/engagements/{e.id}/asset-links")).status_code == 403
