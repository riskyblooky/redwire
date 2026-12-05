"""Engagement comparison: counts and visibility."""

from __future__ import annotations
from tests.factories import _make_engagement


async def test_compare_counts_findings_of_engagements_without_a_client(client, db_session, make_user,
                                                                        authenticate_as):
    from tests.factories import _make_finding
    admin = await make_user(role="admin")
    a = await _make_engagement(db_session, client_id=None)
    b = await _make_engagement(db_session, client_id=None)
    await _make_finding(db_session, b)
    await _make_finding(db_session, b)
    authenticate_as(admin)

    r = await client.get("/engagements/compare/summary", params={"a": a.id, "b": b.id})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["b"]["finding_count"] == 2 and body["a"]["finding_count"] == 0


async def test_compare_hides_engagements_the_caller_cannot_view(client, db_session, make_user, authenticate_as):
    outsider = await make_user()
    a, b = await _make_engagement(db_session), await _make_engagement(db_session)
    authenticate_as(outsider)
    r = await client.get("/engagements/compare/summary", params={"a": a.id, "b": b.id})
    assert r.status_code == 404
