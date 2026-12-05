"""Intel is global (no engagement activity log), so its writes push an
``intel_updated`` nudge to dashboard/global, which open Intelligence pages
listen for (same pattern as infra's ``infra_updated``)."""

from __future__ import annotations

import pytest


@pytest.fixture
def nudges(monkeypatch):
    import routers.intel
    seen = []

    async def fake(resource_type, resource_id, event_type, *a, **kw):
        seen.append((resource_type, resource_id, event_type))
    monkeypatch.setattr(routers.intel, "broadcast_live", fake)
    return seen


async def test_intel_item_writes_nudge_open_pages(client, make_user, authenticate_as, nudges):
    authenticate_as(await make_user(role="admin"))
    r = await client.post("/intel/items", json={"title": "CVE watch"})
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    assert (await client.put(f"/intel/items/{iid}", json={"title": "CVE watch 2"})).status_code == 200
    assert (await client.delete(f"/intel/items/{iid}")).status_code == 204
    assert nudges == [("dashboard", "global", "intel_updated")] * 3


async def test_failed_write_does_not_nudge(client, make_user, authenticate_as, nudges):
    authenticate_as(await make_user(role="admin"))
    assert (await client.put("/intel/items/missing", json={"title": "x"})).status_code == 404
    assert nudges == []
