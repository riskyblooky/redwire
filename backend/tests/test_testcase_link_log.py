"""Linking a finding or an asset from the test case side logs through
utils.audit_links.log_link_change, so the entry reads the same as one made
from the other record's page."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from tests.factories import _make_engagement, _make_finding, _make_testcase


async def test_testcase_link_routes_log_like_the_other_side(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.discussion import ActivityLog
    eng = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng)
    tc = await _make_testcase(db_session, eng.id)
    asset = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="dc01", identifier="10.0.0.1",
                  asset_type="HOST")
    db_session.add(asset)
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))

    for other, oid in (("findings", finding.id), ("assets", asset.id)):
        assert (await client.post(f"/testcases/{tc.id}/{other}/{oid}")).status_code == 204
        assert (await client.delete(f"/testcases/{tc.id}/{other}/{oid}")).status_code == 204

    db_session.expunge_all()
    rows = (await db_session.execute(select(ActivityLog.action, ActivityLog.details).where(
        ActivityLog.resource_type == "testcase", ActivityLog.resource_id == tc.id))).all()
    assert set(rows) == {
        ("linked_finding", f"Linked finding {finding.id}"),
        ("unlinked_finding", f"Unlinked finding {finding.id}"),
        ("linked_asset", f"Linked asset {asset.id}"),
        ("unlinked_asset", f"Unlinked asset {asset.id}"),
    }
