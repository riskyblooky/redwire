"""A type that differs from an existing one only in case or separators is
refused: records match types that way, so both would claim the same rows."""

from __future__ import annotations

import uuid


async def test_similar_type_names_refused(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    base = f"Jump Box {uuid.uuid4().hex[:6]}"
    r = await client.post("/configurable-types/infra", json={"name": base})
    assert r.status_code == 201, r.text
    first = r.json()["id"]

    for variant in (base.upper(), base.replace(" ", "_"), base.replace(" ", "-").lower()):
        r = await client.post("/configurable-types/infra", json={"name": variant})
        assert r.status_code == 409, (variant, r.text)

    # Renaming onto another type's key is refused; recasing itself is fine.
    other = (await client.post("/configurable-types/infra", json={"name": f"Other {uuid.uuid4().hex[:6]}"})).json()["id"]
    assert (await client.put(f"/configurable-types/infra/{other}", json={"name": base.lower()})).status_code == 409
    assert (await client.put(f"/configurable-types/infra/{first}", json={"name": base.upper()})).status_code == 200
