"""Note version history: list (no content, with size), get one, restore
(snapshots the current state first, logs, refuses while another editor has
the note's Y.js room open), and the note's own view / edit gates."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from tests.factories import _assign, _make_engagement, _make_engagement_role


async def _setup(db_session, make_user, perms=("engagement_view", "note_view", "note_edit")):
    from models.note import Note
    from models.version_history import VersionHistory

    eng = await _make_engagement(db_session)
    author = await make_user(full_name="Nora Notes")
    role = await _make_engagement_role(db_session, list(perms))
    await _assign(db_session, author, eng, role)
    note = Note(id=str(uuid.uuid4()), engagement_id=eng.id, title="Current title",
                content="current body", created_by=author.id)
    db_session.add(note)
    await db_session.flush()
    v1 = VersionHistory(id=str(uuid.uuid4()), entity_type="note", entity_id=note.id, version=1,
                        snapshot={"title": "Old title", "content": "old body!"},
                        changed_fields=["title", "content"], changed_by=author.id)
    db_session.add(v1)
    await db_session.commit()
    return eng, author, note, v1


@pytest.fixture
def no_presence(monkeypatch):
    """Nobody in any Y.js room; returns a setter for the note room's members."""
    from utils.ws_bus import bus
    rooms: dict[str, list[dict]] = {}

    async def plist(rt, key):
        return rooms.get(key, [])
    monkeypatch.setattr(bus, "presence_list", plist)
    return lambda key, *members: rooms.__setitem__(key, list(members))


async def test_list_and_get(client, db_session, make_user, authenticate_as):
    _, author, note, v1 = await _setup(db_session, make_user)
    authenticate_as(author)

    r = await client.get(f"/notes/{note.id}/versions")
    assert r.status_code == 200, r.text
    listed = r.json()
    assert len(listed) == 1
    row = listed[0]
    assert row["id"] == v1.id and row["version"] == 1
    assert row["changed_by"] == author.id and row["changed_by_full_name"] == "Nora Notes"
    assert row["size"] == len("old body!")
    assert "content" not in row and "snapshot" not in row

    r = await client.get(f"/notes/{note.id}/versions/{v1.id}")
    assert r.status_code == 200, r.text
    detail = r.json()
    assert detail["content"] == "old body!" and detail["title"] == "Old title"
    assert detail["size"] == len("old body!") and detail["version"] == 1


async def test_version_of_another_note_is_404(client, db_session, make_user, authenticate_as):
    from models.note import Note
    eng, author, note, v1 = await _setup(db_session, make_user)
    other = Note(id=str(uuid.uuid4()), engagement_id=eng.id, title="o", content="", created_by=author.id)
    db_session.add(other)
    await db_session.commit()
    authenticate_as(author)
    assert (await client.get(f"/notes/{other.id}/versions/{v1.id}")).status_code == 404
    assert (await client.post(f"/notes/{other.id}/versions/{v1.id}/restore")).status_code == 404
    assert (await client.get(f"/notes/{uuid.uuid4()}/versions")).status_code == 404


async def test_restore_snapshots_current_and_logs(client, db_session, make_user, authenticate_as, no_presence):
    from models.discussion import ActivityLog
    from models.note import Note
    from models.version_history import VersionHistory
    _, author, note, v1 = await _setup(db_session, make_user)
    authenticate_as(author)
    note_id, author_id = note.id, author.id

    r = await client.post(f"/notes/{note_id}/versions/{v1.id}/restore")
    assert r.status_code == 200, r.text
    assert r.json() == {"restored_version": 1}

    fresh = (await db_session.execute(select(Note).where(Note.id == note_id).execution_options(populate_existing=True))).scalar_one()
    assert fresh.title == "Old title" and fresh.content == "old body!"
    assert fresh.updated_by == author_id

    versions = (await db_session.execute(
        select(VersionHistory).where(VersionHistory.entity_type == "note", VersionHistory.entity_id == note_id)
        .order_by(VersionHistory.version)
    )).scalars().all()
    assert [v.version for v in versions] == [1, 2]
    assert versions[1].snapshot == {"title": "Current title", "content": "current body"}
    assert sorted(versions[1].changed_fields) == ["content", "title"]
    assert versions[1].changed_by == author_id

    log = (await db_session.execute(
        select(ActivityLog).where(ActivityLog.resource_type == "note", ActivityLog.resource_id == note_id,
                                  ActivityLog.action == "restored_version")
    )).scalar_one_or_none()
    assert log is not None and "version 1" in log.details

    # And the new snapshot is listed, newest first.
    listed = (await client.get(f"/notes/{note_id}/versions")).json()
    assert [v["version"] for v in listed] == [2, 1]
    assert listed[0]["size"] == len("current body")


async def test_without_note_view_is_403(client, db_session, make_user, authenticate_as, no_presence):
    eng, _, note, v1 = await _setup(db_session, make_user)
    blind = await make_user()
    await _assign(db_session, blind, eng, await _make_engagement_role(db_session, ["engagement_view"]))
    await db_session.commit()
    authenticate_as(blind)
    assert (await client.get(f"/notes/{note.id}/versions")).status_code == 403
    assert (await client.get(f"/notes/{note.id}/versions/{v1.id}")).status_code == 403
    assert (await client.post(f"/notes/{note.id}/versions/{v1.id}/restore")).status_code == 403


async def test_restore_follows_the_edit_ownership_rule(client, db_session, make_user, authenticate_as, no_presence):
    """note_edit covers your own notes only; someone else's needs note_edit_any.
    Viewing history needs only note_view."""
    eng, _, note, v1 = await _setup(db_session, make_user)
    other, any_editor = await make_user(), await make_user()
    await _assign(db_session, other, eng, await _make_engagement_role(
        db_session, ["engagement_view", "note_view", "note_edit"]))
    await _assign(db_session, any_editor, eng, await _make_engagement_role(
        db_session, ["engagement_view", "note_view", "note_edit_any"]))
    await db_session.commit()

    authenticate_as(other)
    assert (await client.get(f"/notes/{note.id}/versions")).status_code == 200
    assert (await client.post(f"/notes/{note.id}/versions/{v1.id}/restore")).status_code == 403
    authenticate_as(any_editor)
    assert (await client.post(f"/notes/{note.id}/versions/{v1.id}/restore")).status_code == 200


async def test_restore_refused_while_another_editor_is_live(client, db_session, make_user, authenticate_as, no_presence):
    from models.note import Note
    _, author, note, v1 = await _setup(db_session, make_user)
    authenticate_as(author)
    url = f"/notes/{note.id}/versions/{v1.id}/restore"
    note_id, author_id = note.id, author.id

    no_presence(note_id, {"id": "someone-else", "tab": "x", "can_edit": True})
    r = await client.post(url, headers={"X-Tab-Id": "mine"})
    assert r.status_code == 409, r.text
    assert (await db_session.execute(select(Note.content).where(Note.id == note_id))).scalar_one() == "current body"

    # The same user's editor in another tab blocks too; a viewer doesn't;
    # the restoring tab's own editor doesn't.
    no_presence(note_id, {"id": author_id, "tab": "other-tab", "can_edit": True})
    assert (await client.post(url, headers={"X-Tab-Id": "mine"})).status_code == 409
    no_presence(note_id, {"id": "viewer", "tab": "v", "can_edit": False},
                {"id": author_id, "tab": "mine", "can_edit": True})
    assert (await client.post(url, headers={"X-Tab-Id": "mine"})).status_code == 200
