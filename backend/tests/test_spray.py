"""Password-spray campaigns: import side effects and their permission gates."""

from __future__ import annotations
from tests.factories import _assign, _make_engagement, _make_engagement_role


def _spray(eng_id, create_missing_assets):
    return {
        "engagement_id": eng_id, "name": "spray", "protocol": "smb",
        "create_missing_assets": create_missing_assets,
        "results": [{"username": "bob", "result": "failed", "target_host": "10.1.2.3"}],
    }


async def test_spray_auto_inventory_needs_asset_create(client, db_session, make_user, authenticate_as):
    from sqlalchemy import func, select
    from models.asset import Asset

    eng = await _make_engagement(db_session)
    op = await make_user(role="operator")
    await _assign(db_session, op, eng, await _make_engagement_role(db_session, ["engagement_view", "vault_create"]))
    authenticate_as(op)

    r = await client.post("/spray/commit", json=_spray(eng.id, True))
    assert r.status_code == 403
    assert "asset_create" in r.json()["detail"]

    # Without the auto-inventory the same user may commit, and no asset appears.
    r = await client.post("/spray/commit", json=_spray(eng.id, False))
    assert r.status_code == 201, r.text
    n = (await db_session.execute(select(func.count()).select_from(Asset).where(Asset.engagement_id == eng.id))).scalar()
    assert n == 0
