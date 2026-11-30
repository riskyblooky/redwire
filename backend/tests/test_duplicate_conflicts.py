"""A duplicate name is a 409; any other failure at commit (an outage, a bad
reference) keeps its real error instead of being reported as "already
exists" (the create/update wrappers caught every exception as one)."""

from __future__ import annotations

import uuid

import pytest


async def test_duplicate_type_is_409_and_other_failures_are_not_duplicates(
        client, db_session, make_user, authenticate_as, monkeypatch):
    authenticate_as(await make_user(role="admin"))
    name = f"dup-{uuid.uuid4().hex[:8]}"
    assert (await client.post("/configurable-types/asset", json={"name": name})).status_code in (200, 201)
    r = await client.post("/configurable-types/asset", json={"name": name})
    assert r.status_code == 409, r.text
    # The 409's rollback expired the shared user object; sign in afresh.
    authenticate_as(await make_user(role="admin"))

    async def outage():
        raise RuntimeError("database unavailable")
    monkeypatch.setattr(db_session, "commit", outage)
    with pytest.raises(RuntimeError):
        await client.post("/configurable-types/asset", json={"name": f"{name}-2"})
