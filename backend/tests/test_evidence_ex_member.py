"""Creating a record doesn't stand in for the permission to write to it:
evidence upload to your own finding / test case needs evidence_create, and
editing or resolving your own thread needs discussion_edit, so a creator
who was removed (GHSA-7x2f-ff7r-h388 #1) or downgraded to a view-only role
can't keep writing."""

from __future__ import annotations

import uuid

import pytest

from tests.test_authz_boundaries import _assign, _make_engagement, _make_engagement_role, _make_finding


@pytest.fixture(autouse=True)
def _no_minio(monkeypatch):
    from utils.storage import storage_service

    async def fake_upload(content, name, content_type=None):
        return name
    monkeypatch.setattr(storage_service, "upload_file", fake_upload)


async def _testcase(db, eng, creator):
    from models.testcase import TestCase
    tc = TestCase(id=str(uuid.uuid4()), engagement_id=eng.id, title="t", category="c", description="d",
                  created_by=creator.id)
    db.add(tc)
    await db.flush()
    return tc


async def _upload(client, path):
    return await client.post(path, files={"file": ("a.txt", b"hello", "text/plain")})


async def _item(db, kind, eng, creator):
    if kind == "finding":
        return await _make_finding(db, eng, created_by=creator.id)
    return await _testcase(db, eng, creator)


@pytest.mark.parametrize("kind", ["finding", "testcase"])
async def test_ex_member_creator_blocked(kind, client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    creator = await make_user(role="operator")
    item = await _item(db_session, kind, eng, creator)
    authenticate_as(creator)
    assert (await _upload(client, f"/{kind}s/{item.id}/evidence")).status_code == 403


@pytest.mark.parametrize("kind", ["finding", "testcase"])
async def test_creator_needs_evidence_create(kind, client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    viewer, uploader = await make_user(role="operator"), await make_user(role="operator")
    await _assign(db_session, viewer, eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await _assign(db_session, uploader, eng, await _make_engagement_role(
        db_session, ["engagement_view", "evidence_create"]))
    mine = await _item(db_session, kind, eng, viewer)
    authenticate_as(viewer)
    assert (await _upload(client, f"/{kind}s/{mine.id}/evidence")).status_code == 403

    theirs = await _item(db_session, kind, eng, uploader)
    authenticate_as(uploader)
    r = await _upload(client, f"/{kind}s/{theirs.id}/evidence")
    assert r.status_code == 201, r.text


async def test_thread_creator_needs_discussion_edit(client, db_session, make_user, authenticate_as):
    from models.discussion import Thread
    eng = await _make_engagement(db_session)
    finding = await _make_finding(db_session, eng)
    creator, editor = await make_user(role="operator"), await make_user(role="operator")
    await _assign(db_session, creator, eng, await _make_engagement_role(
        db_session, ["engagement_view", "finding_view", "discussion_view"]))
    await _assign(db_session, editor, eng, await _make_engagement_role(
        db_session, ["engagement_view", "finding_view", "discussion_view", "discussion_edit"]))
    thread = Thread(id=str(uuid.uuid4()), engagement_id=eng.id, resource_type="finding",
                    resource_id=finding.id, title="t", created_by=creator.id)
    db_session.add(thread)
    await db_session.commit()

    authenticate_as(creator)  # downgraded after creating it
    assert (await client.put(f"/discussions/threads/{thread.id}", json={"title": "x"})).status_code == 403
    assert (await client.post(f"/discussions/threads/{thread.id}/resolve")).status_code == 403

    authenticate_as(editor)
    assert (await client.put(f"/discussions/threads/{thread.id}", json={"title": "x"})).status_code == 200
    assert (await client.post(f"/discussions/threads/{thread.id}/resolve")).status_code == 200
