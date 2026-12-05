"""Evidence rules: replacing files, VERIFIED findings, change details."""

from __future__ import annotations
import uuid
import pytest
from sqlalchemy import select
from models.discussion import ActivityLog
from models.evidence import Evidence
from models.finding import FindingStatus
from tests.factories import _make_engagement, _make_finding


@pytest.fixture(autouse=True)
def _no_minio(monkeypatch):
    from utils.storage import storage_service
    uploaded = {}

    async def fake_upload(content, name, content_type=None):
        uploaded[name] = content_type
        return name
    monkeypatch.setattr(storage_service, "upload_file", fake_upload)
    return uploaded

async def _evidence(db, finding, eng, name="shot.png"):
    ev = Evidence(id=str(uuid.uuid4()), finding_id=finding.id if finding else None, engagement_id=eng.id,
                  filename=name, original_filename=name, file_path=name, file_size=1, mime_type="image/png")
    db.add(ev)
    await db.flush()
    return ev


async def test_replace_file_ignores_client_mime(client, db_session, make_user, authenticate_as, _no_minio):
    eng = await _make_engagement(db_session)
    ev = await _evidence(db_session, await _make_finding(db_session, eng), eng, f"{uuid.uuid4()}.png")
    authenticate_as(await make_user(role="admin"))
    r = await client.put(f"/evidence/{ev.id}/replace-file",
                         files={"file": ("x.png", b"<script>alert(1)</script>", "text/html")})
    assert r.status_code == 200, r.text
    assert r.json()["mime_type"] == "image/png" and _no_minio[ev.filename] == "image/png"


async def test_no_new_evidence_on_verified_finding(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng, status=FindingStatus.VERIFIED)
    authenticate_as(await make_user(role="admin"))
    r = await client.post(f"/findings/{f.id}/evidence", files={"file": ("a.txt", b"x", "text/plain")})
    assert r.status_code == 409


async def test_no_relink_into_verified_finding(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    verified = await _make_finding(db_session, eng, status=FindingStatus.VERIFIED)
    ev = await _evidence(db_session, None, eng)
    authenticate_as(await make_user(role="admin"))
    r = await client.put(f"/evidence/{ev.id}", json={"finding_id": verified.id})
    assert r.status_code == 409, r.text


async def test_evidence_change_details_include_link(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    ev = await _evidence(db_session, None, eng)
    authenticate_as(await make_user(role="admin"))
    r = await client.put(f"/evidence/{ev.id}", json={"finding_id": f.id, "classification_level": "CUI"})
    assert r.status_code == 200, r.text
    log = (await db_session.execute(select(ActivityLog).where(
        ActivityLog.resource_id == ev.id, ActivityLog.action == "updated_evidence"))).scalars().one()
    assert "link" in log.details and "classification" in log.details
