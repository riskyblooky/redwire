"""GET /assets as a server-paged list: the filters the assets tab used to
apply to one page in the browser now apply on the server, the total is in
both the body and X-Total-Count, search ranks whole matches first and
escapes LIKE wildcards, and /assets/facets lists the creators."""

from __future__ import annotations
import uuid
import pytest
from datetime import datetime, timedelta
from models.asset import Asset
from models.asset_port import AssetPort, PortProtocol, PortState
from tests.factories import _make_engagement


@pytest.fixture
async def eng(db_session, make_user):
    e = await _make_engagement(db_session)
    alice = await make_user(username=f"alice-{uuid.uuid4().hex[:6]}")
    now = datetime.utcnow()
    specs = [
        ("dc", "IP Address", True, False, False, alice.id, 0),
        ("dc01", "IP Address", True, True, True, None, 1),
        ("web-dc-proxy", "Domain", False, False, False, alice.id, 2),
        ("100%_host", "Server", True, False, False, None, 3),
    ]
    rows = {}
    for name, typ, scope, scanned, pwned, creator, age in specs:
        a = Asset(id=str(uuid.uuid4()), engagement_id=e.id, name=name, asset_type=typ, identifier=f"{name}.corp",
                  in_scope=scope, is_scanned=scanned, is_pwned=pwned, created_by=creator,
                  created_at=now - timedelta(days=age))
        db_session.add(a)
        rows[name] = a
    await db_session.flush()
    db_session.add(AssetPort(id=str(uuid.uuid4()), asset_id=rows["dc01"].id, port_number=445,
                             protocol=PortProtocol.TCP, state=PortState.OPEN, service_name="microsoft-ds"))
    await db_session.commit()
    return e, alice


def _names(r):
    assert r.status_code == 200, r.text
    body = r.json()
    assert r.headers["X-Total-Count"] == str(body["total"])
    return [a["name"] for a in body["items"]]


async def test_server_side_filters(client, make_user, authenticate_as, eng):
    e, alice = eng
    authenticate_as(await make_user(role="admin"))
    base = {"engagement_id": e.id, "sort_by": "name"}
    assert _names(await client.get("/assets", params={**base, "in_scope": "false"})) == ["web-dc-proxy"]
    assert _names(await client.get("/assets", params={**base, "is_pwned": "true"})) == ["dc01"]
    assert _names(await client.get("/assets", params={**base, "is_scanned": "false", "limit": 1})) == ["100%_host"]
    r = await client.get("/assets", params={**base, "is_scanned": "false", "limit": 1})
    assert r.json()["total"] == 3, "the total counts every match, not the page"
    assert _names(await client.get("/assets", params={**base, "asset_type": ["Domain", "Server"]})) == \
        ["100%_host", "web-dc-proxy"]
    assert _names(await client.get("/assets", params={**base, "created_by": alice.username})) == ["dc", "web-dc-proxy"]
    assert _names(await client.get("/assets", params={**base, "port": 445})) == ["dc01"]
    assert _names(await client.get("/assets", params={**base, "q": "microsoft"})) == ["dc01"], "port service text"


async def test_ranked_and_escaped_search(client, make_user, authenticate_as, eng):
    e, _ = eng
    authenticate_as(await make_user(role="admin"))
    assert _names(await client.get("/assets", params={"engagement_id": e.id, "q": "dc"})) == \
        ["dc", "web-dc-proxy", "dc01"]
    assert _names(await client.get("/assets", params={"engagement_id": e.id, "q": "100%"})) == ["100%_host"]
    assert _names(await client.get("/assets", params={"engagement_id": e.id, "q": "%"})) == ["100%_host"]


async def test_facets(client, make_user, authenticate_as, eng):
    e, alice = eng
    authenticate_as(await make_user(role="admin"))
    facets = (await client.get("/assets/facets", params={"engagement_id": e.id})).json()
    assert facets["total"] == 4
    assert [c["username"] for c in facets["creators"]] == [alice.username]


async def test_port_filter_does_not_multiply_the_thread_count(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.asset_port import AssetPort
    from models.discussion import Thread
    admin = await make_user(role="admin")
    eng = await _make_engagement(db_session)
    host = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="web", asset_type="Server",
                 identifier="10.6.6.6", created_by=admin.id)
    db_session.add(host)
    await db_session.flush()
    for n in (80, 443, 8080):
        db_session.add(AssetPort(id=str(uuid.uuid4()), asset_id=host.id, port_number=n, protocol="TCP",
                                 state="OPEN", service_name="http"))
    db_session.add(Thread(id=str(uuid.uuid4()), engagement_id=eng.id, resource_type="asset",
                          resource_id=host.id, title="t", created_by=admin.id))
    await db_session.flush()
    authenticate_as(admin)

    r = await client.get("/assets", params={"engagement_id": eng.id, "service": "http"})

    assert r.status_code == 200, r.text
    body = r.json()
    rows = body["items"] if isinstance(body, dict) else body
    [row] = [a for a in rows if a["id"] == host.id]
    assert row["unresolved_thread_count"] == 1


@pytest.mark.parametrize("sort_by", ["unresolved_thread_count", "created_by_username"])
async def test_asset_list_sorts_by_discussions_and_creator(sort_by, client, db_session, make_user,
                                                           authenticate_as):
    from datetime import datetime
    from models.asset import Asset
    from models.discussion import Thread
    admin = await make_user(role="admin", username=f"aaa_{uuid.uuid4().hex[:6]}")
    zed = await make_user(username=f"zzz_{uuid.uuid4().hex[:6]}")
    eng = await _make_engagement(db_session)
    # "quiet" is the newer asset, so created_at order would put it first.
    busy = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="busy", asset_type="Server",
                 identifier="10.5.5.1", created_by=zed.id, created_at=datetime(2026, 1, 1))
    quiet = Asset(id=str(uuid.uuid4()), engagement_id=eng.id, name="quiet", asset_type="Server",
                  identifier="10.5.5.2", created_by=admin.id, created_at=datetime(2026, 2, 1))
    db_session.add_all([busy, quiet])
    await db_session.flush()
    db_session.add_all([Thread(id=str(uuid.uuid4()), engagement_id=eng.id, resource_type="asset",
                               resource_id=busy.id, title=f"t{i}", created_by=admin.id) for i in range(2)])
    await db_session.flush()
    authenticate_as(admin)

    r = await client.get("/assets", params={"engagement_id": eng.id, "sort_by": sort_by, "sort_order": "desc"})

    assert r.status_code == 200, r.text
    body = r.json()
    rows = body["items"] if isinstance(body, dict) else body
    assert [a["name"] for a in rows] == ["busy", "quiet"]
