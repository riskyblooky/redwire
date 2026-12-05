"""Version history is one implementation for findings, test cases and
assets (utils.versioning.list_versions / get_version / load_version): same
shapes, the acting user as changed_by + _username / _full_name /
_profile_photo, a version of another record is a 404, and a restore
answers {"restored_version": n}."""

from __future__ import annotations
import uuid
import pytest
from tests.factories import _make_engagement, _make_finding
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError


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


def _row(entity_id, version, **kw):
    return dict(id=str(uuid.uuid4()), entity_type="finding", entity_id=entity_id,
                version=version, snapshot={}, changed_fields=[], **kw)


async def test_duplicate_version_is_refused_by_the_database(db_session):
    from models.version_history import VersionHistory

    eid = str(uuid.uuid4())
    await db_session.execute(insert(VersionHistory).values(**_row(eid, 1)))
    with pytest.raises(IntegrityError):
        async with db_session.begin_nested():
            await db_session.execute(insert(VersionHistory).values(**_row(eid, 1)))


async def test_snapshot_retries_past_a_concurrent_writer(db_session, make_user, monkeypatch):
    from models.version_history import VersionHistory
    from utils.versioning import create_version_snapshot

    user = await make_user()
    eng = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng, created_by=user.id)

    # Another writer takes version 1 between our MAX read and our INSERT.
    real_execute = db_session.execute
    raced = []

    async def racing_execute(stmt, *a, **k):
        result = await real_execute(stmt, *a, **k)
        if not raced and "max(version_history.version)" in str(stmt).lower():
            raced.append(True)
            await real_execute(insert(VersionHistory).values(**_row(finding.id, 1)))
        return result
    monkeypatch.setattr(db_session, "execute", racing_execute)

    await create_version_snapshot(db_session, finding, "finding", {"title": "new title"}, user.id)

    monkeypatch.setattr(db_session, "execute", real_execute)
    rows = (await db_session.execute(
        select(VersionHistory.version, VersionHistory.changed_by)
        .where(VersionHistory.entity_id == finding.id).order_by(VersionHistory.version)
    )).all()
    assert raced
    assert [r.version for r in rows] == [1, 2]
    assert rows[1].changed_by == user.id  # ours, on the retry


def test_score_fields_are_versioned():
    from utils.versioning import FINDING_VERSIONED_FIELDS
    assert {"score_model", "score_inputs"} <= set(FINDING_VERSIONED_FIELDS)


async def test_legacy_snapshot_restore_drops_stale_inputs(client, db_session, make_user, authenticate_as):
    from models.version_history import VersionHistory
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng, cvss_vector="NEW", cvss_score=9.0,
                            score_model="cvss31", score_inputs={"AV": "N"})
    v = VersionHistory(id=str(uuid.uuid4()), entity_type="finding", entity_id=f.id, version=1,
                       snapshot={"cvss_vector": "OLD", "cvss_score": 3.0}, changed_fields=["cvss_vector"])
    db_session.add(v)
    await db_session.flush()
    authenticate_as(await make_user(role="admin"))
    r = await client.post(f"/findings/{f.id}/versions/{v.id}/restore")
    assert r.status_code == 200, r.text
    await db_session.refresh(f)
    assert f.cvss_vector == "OLD" and f.score_model is None and f.score_inputs is None
