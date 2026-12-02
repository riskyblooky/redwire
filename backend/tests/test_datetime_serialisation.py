"""Every datetime a response carries says what it is: an Instant (UTC,
serialised with Z) or a WallClock value (as entered, no zone). A bare
``datetime`` would go out without an offset and be read as local time."""

from __future__ import annotations

import datetime as dt
import typing

from pydantic import PlainSerializer


def _bare(annotation, metadata=()) -> bool:
    if any(isinstance(m, PlainSerializer) for m in metadata):
        return False
    if typing.get_origin(annotation) is typing.Annotated:
        args = typing.get_args(annotation)
        return _bare(args[0], args[1:])
    if annotation is dt.datetime:
        return True
    return any(_bare(a) for a in typing.get_args(annotation))


def test_response_datetimes_are_instant_or_wall_clock():
    import main
    from fastapi.routing import APIRoute
    from utils.user_refs import _models_in
    bare, seen = set(), set()
    for r in main.app.routes:
        if isinstance(r, APIRoute) and r.response_model is not None:
            for m in _models_in(r.response_model, seen):
                bare |= {f"{m.__module__}.{m.__name__}.{n}" for n, f in m.model_fields.items()
                         if _bare(f.annotation, f.metadata)}
    assert not bare, "use schemas.base.Instant / WallClock: " + ", ".join(sorted(bare))


async def test_instants_carry_z_and_wall_clock_doesnt(client, db_session, make_user, authenticate_as):
    from tests.test_authz_boundaries import _make_engagement, _make_finding
    eng = await _make_engagement(db_session)
    f = await _make_finding(db_session, eng)
    authenticate_as(await make_user(role="admin"))
    finding = (await client.get(f"/findings/{f.id}")).json()
    assert finding["created_at"].endswith("Z") and finding["updated_at"].endswith("Z"), finding["created_at"]
    engagement = (await client.get(f"/engagements/{eng.id}")).json()
    assert engagement["created_at"].endswith("Z")
    assert engagement["start_date"] is None or not engagement["start_date"].endswith("Z")
