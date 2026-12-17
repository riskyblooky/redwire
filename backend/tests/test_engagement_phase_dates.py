"""Phases still in their automatic layout follow the engagement's date
range; phases someone has adjusted stay where they were put."""

from __future__ import annotations


async def _phases(client, eid):
    r = await client.get(f"/engagements/{eid}/phases")
    assert r.status_code == 200, r.text
    return {p["phase_name"]: p for p in r.json()}


async def test_auto_phases_follow_dates_custom_ones_stay(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/engagements", json={
        "name": "Phase follow", "client_name": "c", "engagement_type": "Red Team",
        "start_date": "2027-01-01T00:00:00",
    })
    assert r.status_code in (200, 201), r.text
    eid = r.json()["id"]
    phases = await _phases(client, eid)
    assert len(phases) == 4
    assert all(p["planned_start"] is None for p in phases.values())  # no end date yet

    # Setting the end date dates the undated phases.
    assert (await client.put(f"/engagements/{eid}", json={"end_date": "2027-01-29T00:00:00"})).status_code == 200
    phases = await _phases(client, eid)
    assert phases["SCOPING"]["planned_start"].startswith("2027-01-01")
    assert phases["REPORTING"]["planned_end"].startswith("2027-01-29")

    # Moving the range moves the automatic layout with it.
    assert (await client.put(f"/engagements/{eid}", json={
        "start_date": "2027-02-01T00:00:00", "end_date": "2027-03-01T00:00:00",
    })).status_code == 200
    phases = await _phases(client, eid)
    assert phases["SCOPING"]["planned_start"].startswith("2027-02-01")
    assert phases["PLANNING"]["planned_start"].startswith("2027-02-08")
    assert phases["REPORTING"]["planned_end"].startswith("2027-03-01")

    # Once a phase is adjusted by hand, date changes leave all of them alone.
    r = await client.put(f"/engagements/{eid}/phases", json=[
        {"id": phases["PLANNING"]["id"], "planned_end": "2027-02-20T00:00:00"},
    ])
    assert r.status_code == 200, r.text
    before = await _phases(client, eid)
    assert (await client.put(f"/engagements/{eid}", json={"end_date": "2027-04-01T00:00:00"})).status_code == 200
    assert await _phases(client, eid) == before


async def _adjusted_engagement(client):
    r = await client.post("/engagements", json={
        "name": "Phase shift", "client_name": "c", "engagement_type": "Red Team",
        "start_date": "2027-01-01T00:00:00", "end_date": "2027-01-29T00:00:00",
    })
    assert r.status_code in (200, 201), r.text
    eid = r.json()["id"]
    phases = await _phases(client, eid)
    r = await client.put(f"/engagements/{eid}/phases", json=[
        {"id": phases["PLANNING"]["id"], "planned_end": "2027-01-20T00:00:00"},
    ])
    assert r.status_code == 200, r.text
    return eid, await _phases(client, eid)


async def test_move_shifts_adjusted_phases_in_one_request(client, make_user, authenticate_as):
    """D2: a Planning move with hand-adjusted phases is one atomic save: the
    engagement update shifts them (shift_phases_days) in its transaction."""
    authenticate_as(await make_user(role="admin"))
    eid, before = await _adjusted_engagement(client)
    r = await client.put(f"/engagements/{eid}", json={
        "start_date": "2027-01-08T00:00:00", "end_date": "2027-02-05T00:00:00", "shift_phases_days": 7,
    })
    assert r.status_code == 200, r.text
    after = await _phases(client, eid)
    assert after["SCOPING"]["planned_start"].startswith("2027-01-08")
    assert after["PLANNING"]["planned_end"].startswith("2027-01-27")  # 01-20 + 7: the adjustment kept
    assert after["REPORTING"]["planned_end"].startswith("2027-02-05")
    # The response carries the shifted phases too (no second request).
    by_name = {p["phase_name"]: p for p in r.json()["phases"]}
    assert by_name["PLANNING"]["planned_end"].startswith("2027-01-27")

    # A resize (no shift) leaves adjusted phases alone, as before.
    snapshot = await _phases(client, eid)
    assert (await client.put(f"/engagements/{eid}", json={"end_date": "2027-03-01T00:00:00"})).status_code == 200
    assert await _phases(client, eid) == snapshot


async def test_failed_move_saves_nothing(client, make_user, authenticate_as):
    """A refused request (bad shift) leaves the dates and the phases as they were."""
    authenticate_as(await make_user(role="admin"))
    eid, before = await _adjusted_engagement(client)
    r = await client.put(f"/engagements/{eid}", json={
        "start_date": "2027-01-08T00:00:00", "end_date": "2027-02-05T00:00:00", "shift_phases_days": 10**6,
    })
    assert r.status_code in (400, 422), r.text
    assert await _phases(client, eid) == before
    eng = (await client.get(f"/engagements/{eid}")).json()
    assert eng["start_date"].startswith("2027-01-01")


async def test_conditional_undo_refuses_after_a_later_change(client, make_user, authenticate_as):
    """D3: Undo sends the dates it set (expected_*); if they changed since,
    it's refused with 409 and nothing is overwritten."""
    authenticate_as(await make_user(role="admin"))
    eid, _ = await _adjusted_engagement(client)
    moved = (await client.put(f"/engagements/{eid}", json={
        "start_date": "2027-01-08T00:00:00", "end_date": "2027-02-05T00:00:00", "shift_phases_days": 7,
    })).json()

    # A colleague changes the end date after the move.
    assert (await client.put(f"/engagements/{eid}", json={"end_date": "2027-02-12T00:00:00"})).status_code == 200
    r = await client.put(f"/engagements/{eid}", json={
        "start_date": "2027-01-01T00:00:00", "end_date": "2027-01-29T00:00:00", "shift_phases_days": -7,
        "expected_start_date": moved["start_date"], "expected_end_date": moved["end_date"],
    })
    assert r.status_code == 409, r.text
    eng = (await client.get(f"/engagements/{eid}")).json()
    assert eng["end_date"].startswith("2027-02-12")

    # Unchanged since: the undo goes through, phases shifted back.
    current = eng
    r = await client.put(f"/engagements/{eid}", json={
        "start_date": "2027-01-01T00:00:00", "end_date": "2027-02-05T00:00:00", "shift_phases_days": -7,
        "expected_start_date": current["start_date"], "expected_end_date": current["end_date"],
    })
    assert r.status_code == 200, r.text
    assert (await _phases(client, eid))["PLANNING"]["planned_end"].startswith("2027-01-20")

    # An open end is matched as null.
    r = await client.put(f"/engagements/{eid}", json={
        "start_date": "2027-01-02T00:00:00", "expected_start_date": "2027-01-01T00:00:00", "expected_end_date": None,
    })
    assert r.status_code == 409, r.text


async def test_conditional_phase_undo(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    eid, phases = await _adjusted_engagement(client)
    pid = phases["PLANNING"]["id"]
    saved = (await client.put(f"/engagements/{eid}/phases", json=[
        {"id": pid, "planned_start": "2027-01-09T00:00:00", "planned_end": "2027-01-21T00:00:00"},
    ])).json()
    saved_planning = next(p for p in saved if p["id"] == pid)
    # Changed since (a colleague): refused, their dates kept.
    assert (await client.put(f"/engagements/{eid}/phases", json=[
        {"id": pid, "planned_end": "2027-01-25T00:00:00"},
    ])).status_code == 200
    r = await client.put(f"/engagements/{eid}/phases", json=[{
        "id": pid, "planned_start": "2027-01-08T00:00:00", "planned_end": "2027-01-20T00:00:00",
        "expected_planned_start": saved_planning["planned_start"], "expected_planned_end": saved_planning["planned_end"],
    }])
    assert r.status_code == 409, r.text
    assert (await _phases(client, eid))["PLANNING"]["planned_end"].startswith("2027-01-25")
    # Matching: applied.
    r = await client.put(f"/engagements/{eid}/phases", json=[{
        "id": pid, "planned_start": "2027-01-08T00:00:00", "planned_end": "2027-01-20T00:00:00",
        "expected_planned_start": "2027-01-09T00:00:00", "expected_planned_end": "2027-01-25T00:00:00",
    }])
    assert r.status_code == 200, r.text
    assert (await _phases(client, eid))["PLANNING"]["planned_end"].startswith("2027-01-20")
