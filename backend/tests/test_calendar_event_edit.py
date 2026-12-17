"""Editing calendar events: every field round-trips (title, description,
location, start/end, all-day); all-day spans are stored as whole days;
the gates match create/delete (shared events need calendar_edit, with no
ownership rule; an OOO block is its creator's, or calendar_manage_ooo);
and the calendar feed carries the new fields (it used to 500 on any
shared event or OOO in range: its response model only described
engagements)."""

from __future__ import annotations

from tests.factories import _grant

EVENT = {"title": "Kickoff", "start_time": "2026-12-01T09:00:00", "end_time": "2026-12-01T10:00:00"}


async def _user(db, make_user, *perms):
    u = await make_user()
    if perms:
        await _grant(db, u, *perms)
    await db.commit()
    return u


async def test_edit_every_field_round_trips(client, db_session, make_user, authenticate_as):
    editor = await _user(db_session, make_user, "calendar_create", "calendar_edit", "calendar_view")
    authenticate_as(editor)
    eid = (await client.post("/calendar/events", json=EVENT)).json()["id"]
    r = await client.put(f"/calendar/events/{eid}", json={
        "title": "Moved", "description": "Room change", "location": "Ops room 2",
        "start_time": "2026-12-02T13:00:00", "end_time": "2026-12-02T14:30:00",
    })
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["title"], got["description"], got["location"]) == ("Moved", "Room change", "Ops room 2")
    assert (got["start_time"], got["end_time"]) == ("2026-12-02T13:00:00", "2026-12-02T14:30:00")
    assert got["is_all_day"] is False and got["updated_by"] == editor.id

    # Clearing an optional field; null on a required one is a 400.
    r = await client.put(f"/calendar/events/{eid}", json={"location": None})
    assert r.status_code == 200 and r.json()["location"] is None
    assert (await client.put(f"/calendar/events/{eid}", json={"title": None})).status_code == 400
    # End before start is refused, also when only one end moves.
    assert (await client.put(f"/calendar/events/{eid}", json={"end_time": "2026-12-01T00:00:00"})).status_code == 400
    # A time sent with an offset keeps its clock reading (wall-clock times
    # have no zone); it used to 500 comparing with the stored naive time.
    r = await client.put(f"/calendar/events/{eid}", json={"end_time": "2026-12-02T16:00:00+02:00"})
    assert r.status_code == 200, r.text
    assert r.json()["end_time"] == "2026-12-02T16:00:00"
    r = await client.post("/calendar/events", json={**EVENT, "start_time": "2026-12-03T09:00:00Z",
                                                    "end_time": "2026-12-03T10:00:00Z"})
    assert r.status_code == 201, r.text
    assert r.json()["start_time"] == "2026-12-03T09:00:00"


async def test_all_day_and_location_round_trip(client, db_session, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/calendar/events", json={
        "title": "Offsite", "location": "HQ, floor 3", "is_all_day": True,
        "start_time": "2026-12-07T10:15:00", "end_time": "2026-12-09T08:00:00",
    })
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["is_all_day"] is True and ev["location"] == "HQ, floor 3"
    # Whole days, inclusive of the last.
    assert (ev["start_time"], ev["end_time"]) == ("2026-12-07T00:00:00", "2026-12-09T23:59:59")

    # Read back, from the list and the feed the calendar page uses.
    items = (await client.get("/calendar/events", params={"start_date": "2026-12-09T12:00:00",
                                                          "end_date": "2026-12-09T13:00:00"})).json()["items"]
    assert ev["id"] in {i["id"] for i in items}
    feed = await client.get("/calendar/feed", params={"start_date": "2026-12-01T00:00:00",
                                                      "end_date": "2026-12-31T00:00:00"})
    assert feed.status_code == 200, feed.text
    item = next(i for i in feed.json() if i["id"] == ev["id"])
    assert item["is_all_day"] is True and item["location"] == "HQ, floor 3" and item["type"] == "event"

    # Turning all-day off keeps the (normalised) times; on again re-normalises.
    r = await client.put(f"/calendar/events/{ev['id']}", json={
        "is_all_day": False, "start_time": "2026-12-07T09:00:00", "end_time": "2026-12-07T17:00:00"})
    assert r.json()["is_all_day"] is False and r.json()["end_time"] == "2026-12-07T17:00:00"
    r = await client.put(f"/calendar/events/{ev['id']}", json={"is_all_day": True})
    assert (r.json()["start_time"], r.json()["end_time"]) == ("2026-12-07T00:00:00", "2026-12-07T23:59:59")


async def test_shared_event_edit_needs_calendar_edit_not_ownership(client, db_session, make_user, authenticate_as):
    author = await _user(db_session, make_user, "calendar_create")
    editor = await _user(db_session, make_user, "calendar_edit")
    authenticate_as(author)
    eid = (await client.post("/calendar/events", json=EVENT)).json()["id"]
    # Creating it doesn't let its author edit it without calendar_edit...
    assert (await client.put(f"/calendar/events/{eid}", json={"title": "Mine"})).status_code == 403
    # ...and calendar_edit edits anyone's shared event.
    authenticate_as(editor)
    assert (await client.put(f"/calendar/events/{eid}", json={"title": "Theirs"})).status_code == 200


async def test_ooo_edit_is_creator_or_manage_ooo(client, db_session, make_user, authenticate_as):
    owner = await _user(db_session, make_user)
    editor = await _user(db_session, make_user, "calendar_edit")
    manager = await _user(db_session, make_user, "calendar_manage_ooo")
    authenticate_as(owner)
    ooo = {"title": "Leave", "event_type": "OOO", "is_all_day": True,
           "start_time": "2026-12-01T00:00:00", "end_time": "2026-12-02T00:00:00"}
    eid = (await client.post("/calendar/events", json=ooo)).json()["id"]
    assert (await client.put(f"/calendar/events/{eid}", json={"location": "Beach"})).status_code == 200

    authenticate_as(editor)  # calendar_edit is for shared events only
    assert (await client.put(f"/calendar/events/{eid}", json={"title": "x"})).status_code == 403
    authenticate_as(manager)
    r = await client.put(f"/calendar/events/{eid}", json={"end_time": "2026-12-04T00:00:00"})
    assert r.status_code == 200 and r.json()["end_time"] == "2026-12-04T23:59:59"
