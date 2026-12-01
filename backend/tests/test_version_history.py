"""Version history is one implementation for findings, test cases and
assets (utils.versioning.list_versions / get_version / load_version): same
shapes, the acting user as changed_by + _username / _full_name /
_profile_photo, a version of another record is a 404, and a restore
answers {"restored_version": n}."""

from __future__ import annotations

import uuid

import pytest

from tests.test_authz_boundaries import _make_engagement, _make_finding


async def _record(db_session, kind, eng):
    from models.asset import Asset
    from models.testcase import TestCase
    if kind == "finding":
        return await _make_finding(db_session, eng, title="Before")
    if kind == "testcase":
        tc = TestCase(id=str(uuid.uuid4()), engagement_id=eng.id, title="Before", category="Recon", description="d")
    else:
        tc = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="Before", asset_type="Host", identifier=str(uuid.uuid4()))
    db_session.add(tc)
    await db_session.flush()
    return tc


@pytest.mark.parametrize("kind, base, field", [
    ("finding", "findings", "title"), ("testcase", "testcases", "title"), ("asset", "assets", "name"),
])
async def test_history_shape_and_restore(client, db_session, make_user, authenticate_as, kind, base, field):
    from models.version_history import VersionHistory
    admin = await make_user(role="admin", full_name="Ada Admin")
    authenticate_as(admin)
    eng = await _make_engagement(db_session)
    rec, other = await _record(db_session, kind, eng), await _record(db_session, kind, eng)
    v = VersionHistory(id=str(uuid.uuid4()), entity_type=kind, entity_id=rec.id, version=1,
                       snapshot={field: "Old value"}, changed_fields=[field], changed_by=admin.id)
    db_session.add(v)
    await db_session.commit()

    listed = (await client.get(f"/{base}/{rec.id}/versions")).json()
    assert listed == [{"id": v.id, "version": 1, "changed_fields": [field], "changed_by": admin.id,
                       "changed_by_username": admin.username, "changed_by_full_name": "Ada Admin",
                       "changed_by_profile_photo": None, "created_at": listed[0]["created_at"]}]
    detail = (await client.get(f"/{base}/{rec.id}/versions/{v.id}")).json()
    assert detail["snapshot"] == {field: "Old value"} and detail["changed_by_full_name"] == "Ada Admin"

    assert (await client.get(f"/{base}/{other.id}/versions/{v.id}")).status_code == 404
    assert (await client.post(f"/{base}/{other.id}/versions/{v.id}/restore")).status_code == 404

    r = await client.post(f"/{base}/{rec.id}/versions/{v.id}/restore")
    assert r.status_code == 200 and r.json() == {"restored_version": 1}, r.text
    assert (await client.get(f"/{base}/{rec.id}")).json()[field] == "Old value"
