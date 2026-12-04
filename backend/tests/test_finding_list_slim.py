"""GET /findings rows leave out the long report sections (the detail GET
carries them): fable_review 4.2 #6."""

from __future__ import annotations

from schemas.finding import FINDING_LIST_OMITS
from tests.factories import _make_engagement, _make_finding


async def test_list_rows_omit_long_sections_detail_keeps_them(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    f.impact = "big impact"
    f.steps_to_reproduce = "1. do it"
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))

    [row] = (await client.get("/findings", params={"engagement_id": eng.id})).json()["items"]
    assert row["id"] == f.id and row["description"]
    assert not set(FINDING_LIST_OMITS) & set(row)

    detail = (await client.get(f"/findings/{f.id}")).json()
    assert detail["impact"] == "big impact" and detail["steps_to_reproduce"] == "1. do it"
