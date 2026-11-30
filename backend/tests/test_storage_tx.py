"""Storage stays in step with the transaction: uncommitted uploads are
removed, deletes wait for the row's delete to commit, and savepoints (the
activity log's, for one) don't decide anything."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from utils import storage_tx
from utils.storage import storage_service


async def _exists(key: str) -> bool:
    try:
        await storage_service.download_file(key)
        return True
    except Exception:
        return False


def _key():
    return f"test-storage-tx/{uuid.uuid4()}.bin"


async def test_upload_rolled_back_is_deleted(db_session):
    key = _key()
    await storage_tx.upload(db_session, b"x", key)
    await db_session.rollback()
    await storage_tx.settle(db_session)
    assert not await _exists(key)


async def test_upload_never_committed_is_deleted(db_session):
    """An HTTPException before the commit: the session just closes."""
    key = _key()
    await storage_tx.upload(db_session, b"x", key)
    await storage_tx.settle(db_session)
    assert not await _exists(key)


async def test_committed_upload_stays(db_session):
    key = _key()
    await storage_tx.upload(db_session, b"x", key)
    await db_session.commit()
    await storage_tx.settle(db_session)
    assert await _exists(key)
    await storage_service.delete_file(key)


async def test_failed_savepoint_keeps_the_upload(db_session):
    key = _key()
    await storage_tx.upload(db_session, b"x", key)
    with pytest.raises(Exception):
        async with db_session.begin_nested():
            await db_session.execute(text("select 1/0"))
    await db_session.commit()
    await storage_tx.settle(db_session)
    assert await _exists(key)
    await storage_service.delete_file(key)


async def test_delete_waits_for_commit(db_session):
    key = _key()
    await storage_service.upload_file(b"x", key)
    storage_tx.delete_after_commit(db_session, key)
    await db_session.rollback()            # the row delete failed
    await storage_tx.settle(db_session)
    assert await _exists(key)

    storage_tx.delete_after_commit(db_session, key)
    await db_session.commit()
    await storage_tx.settle(db_session)
    assert not await _exists(key)


async def test_evidence_delete_that_fails_keeps_the_file(client, db_session, make_user, authenticate_as, monkeypatch):
    from models.evidence import Evidence
    from tests.test_authz_boundaries import _make_engagement
    eng = await _make_engagement(db_session)
    key = _key()
    await storage_service.upload_file(b"evidence", key)
    ev = Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, filename=key, original_filename="e.bin",
                  file_path=key, file_size=8)
    db_session.add(ev)
    await db_session.commit()  # survives the failed delete's rollback below
    ev_id = ev.id
    db_session.expunge_all()
    authenticate_as(await make_user(role="admin"))

    real_commit = db_session.commit

    async def failing_commit():
        raise RuntimeError("commit failed")
    monkeypatch.setattr(db_session, "commit", failing_commit)
    with pytest.raises(RuntimeError):
        await client.delete(f"/evidence/{ev_id}")
    monkeypatch.setattr(db_session, "commit", real_commit)
    await db_session.rollback()
    await storage_tx.settle(db_session)
    assert await _exists(key)  # used to be deleted before the row

    assert (await client.delete(f"/evidence/{ev_id}")).status_code in (200, 204)
    await storage_tx.settle(db_session)
    assert not await _exists(key)


@pytest.mark.parametrize("what", ["item", "feed"])
async def test_intel_delete_removes_attachment_files(what, client, db_session, make_user, authenticate_as):
    """Deleting an intel item, or a feed with its items, cascades the
    attachment rows; their stored files go too (they used to stay)."""
    from models.intel_attachment import IntelAttachment
    from models.intel_feed import IntelFeed
    from models.intel_item import IntelItem
    feed = IntelFeed(id=str(uuid.uuid4()), name="f", url="https://example.invalid/rss")
    item = IntelItem(id=str(uuid.uuid4()), title="i", feed_id=feed.id)
    key = _key()
    await storage_service.upload_file(b"intel", key)
    db_session.add_all([feed, item])
    await db_session.flush()
    db_session.add(IntelAttachment(id=str(uuid.uuid4()), intel_item_id=item.id, filename=key,
                                   original_filename="a.bin", file_size=5))
    await db_session.commit()
    db_session.expunge_all()
    authenticate_as(await make_user(role="admin"))

    url = f"/intel/items/{item.id}" if what == "item" else f"/intel/feeds/{feed.id}"
    assert (await client.delete(url)).status_code == 204
    await storage_tx.settle(db_session)
    assert not await _exists(key)


async def test_evidence_replace_is_transactional(client, db_session, make_user, authenticate_as, monkeypatch):
    """Replacing an evidence file writes a new object: a failed save keeps
    the original and leaves no orphan; a good one deletes the old object."""
    from models.evidence import Evidence
    from tests.test_authz_boundaries import _make_engagement
    eng = await _make_engagement(db_session)
    key = f"{uuid.uuid4()}.txt"
    await storage_service.upload_file(b"original", key)
    ev = Evidence(id=str(uuid.uuid4()), engagement_id=eng.id, filename=key, original_filename="e.txt",
                  file_path=key, file_size=8, mime_type="text/plain")
    db_session.add(ev)
    await db_session.commit()
    ev_id = ev.id
    db_session.expunge_all()
    authenticate_as(await make_user(role="admin"))
    staged = []
    real_upload = storage_tx.upload

    async def spy(db, body, k, ct=None):
        staged.append(k)
        return await real_upload(db, body, k, ct)
    monkeypatch.setattr(storage_tx, "upload", spy)

    real_commit = db_session.commit

    async def failing_commit():
        raise RuntimeError("commit failed")
    monkeypatch.setattr(db_session, "commit", failing_commit)
    with pytest.raises(RuntimeError):
        await client.put(f"/evidence/{ev_id}/replace-file", files={"file": ("e.txt", b"edited", "text/plain")})
    monkeypatch.setattr(db_session, "commit", real_commit)
    await db_session.rollback()
    await storage_tx.settle(db_session)
    assert await storage_service.download_file(key) == b"original"  # used to be overwritten
    assert staged and not await _exists(staged[-1])

    authenticate_as(await make_user(role="admin"))
    r = await client.put(f"/evidence/{ev_id}/replace-file", files={"file": ("e.txt", b"edited", "text/plain")})
    assert r.status_code == 200, r.text
    await storage_tx.settle(db_session)
    new_key = r.json()["filename"]
    assert new_key != key and await storage_service.download_file(new_key) == b"edited"
    assert not await _exists(key)
