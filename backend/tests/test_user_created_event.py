"""``user.created`` (documented for plugins in plugins/README.md) fires
once an account is committed."""

from __future__ import annotations

import uuid

import pytest


@pytest.fixture
def seen():
    from utils.event_bus import event_bus
    events: list[dict] = []

    async def handler(event):
        events.append(event)
    event_bus.register("user.created", handler)
    yield events
    event_bus._handlers["user.created"].remove(handler)


async def test_admin_create_emits_user_created(client, make_user, authenticate_as, seen):
    authenticate_as(await make_user(role="admin"))
    name = f"u{uuid.uuid4().hex[:8]}"
    r = await client.post("/admin/users", json={"username": name, "email": f"{name}@example.com",
                                                "password": "Sup3r-Secret-Pass!", "role": "operator"})
    assert r.status_code in (200, 201), r.text
    assert [(e["username"], e["source"]) for e in seen] == [(name, "admin")]
    assert "password" not in seen[0] and "hashed_password" not in seen[0]
