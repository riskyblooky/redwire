"""The global / admin lists moved onto utils.listing: a filter or search
narrows the rows and the total together, a page is a slice of the same
ordered set, and the old parameter names still work. (test_list_contract
covers the shared contract; this checks that each list's rows actually
honour its own filters.)"""

from __future__ import annotations

import uuid

from models.automation import AutomationRule
from models.client import Client
from models.finding import Tag
from models.security_event import SecurityEvent


def _tok():
    return uuid.uuid4().hex[:10]


async def _check(client, path, params, expect):
    """Rows and total both match `expect`, and paging walks the same set."""
    r = await client.get(path, params=params)
    assert r.status_code == 200, r.text
    body = r.json()
    rows = body.get("items", body.get("rules")) if isinstance(body, dict) else body
    assert int(r.headers["X-Total-Count"]) == len(expect), (path, r.headers["X-Total-Count"])
    got = [expect.key(x) for x in rows]
    assert sorted(got) == sorted(expect), (path, got)
    first = (await client.get(path, params={**params, "skip": 0, "limit": 1})).json()
    second = (await client.get(path, params={**params, "offset": 1, "limit": 1})).json()
    if isinstance(first, dict):
        first, second = first.get("items", first.get("rules")), second.get("items", second.get("rules"))
    assert len(first) == 1 and len(second) == min(1, len(expect) - 1)
    assert not second or expect.key(first[0]) != expect.key(second[0]), "pages overlap"
    return got


class _Keys(list):
    def __init__(self, items, key):
        super().__init__(items)
        self.key = key


async def test_admin_lists_filter_rows_and_total(client, db_session, make_user, authenticate_as):
    t = _tok()
    for i in range(3):
        db_session.add(SecurityEvent(event_type="login", outcome="failure", username=f"{t}-f{i}", ip="192.0.2.9"))
    db_session.add(SecurityEvent(event_type="login", outcome="success", username=f"{t}-s", ip="192.0.2.9"))
    users = [await make_user(role="operator", username=f"{t}-op{i}") for i in range(2)]
    await make_user(role="team_lead", username=f"{t}-lead")
    db_session.add_all([Client(id=str(uuid.uuid4()), name=f"{t} client {i}") for i in range(2)])
    db_session.add_all([Tag(id=str(uuid.uuid4()), name=f"{t}{i}") for i in range(2)])
    db_session.add_all([AutomationRule(id=str(uuid.uuid4()), name=f"{t} rule {i}", trigger_type="finding_created",
                                       is_enabled=bool(i)) for i in range(3)])
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))

    by_user = lambda x: x["username"]  # noqa: E731
    await _check(client, "/admin/security/events", {"outcome": "failure", "q": t},
                 _Keys([f"{t}-f{i}" for i in range(3)], by_user))
    await _check(client, "/admin/users", {"role": "operator", "q": t}, _Keys([u.username for u in users], by_user))
    await _check(client, "/users", {"search": t}, _Keys([u.username for u in users] + [f"{t}-lead"], by_user))
    await _check(client, "/clients", {"q": t}, _Keys([f"{t} client {i}" for i in range(2)], lambda x: x["name"]))
    await _check(client, "/tags", {"q": t}, _Keys([f"{t}{i}" for i in range(2)], lambda x: x["name"]))
    await _check(client, "/automations", {"q": t, "is_enabled": "false"},
                 _Keys([f"{t} rule 0"], lambda x: x["name"]))


async def test_automations_unpaged_by_default_and_sorted(client, db_session, make_user, authenticate_as):
    t = _tok()
    db_session.add_all([AutomationRule(id=str(uuid.uuid4()), name=f"{t} {c}", trigger_type="finding_created")
                        for c in "cab"])
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))
    body = (await client.get("/automations", params={"q": t, "sort_by": "name", "sort_order": "asc"})).json()
    assert body["total"] == 3 and [r["name"] for r in body["rules"]] == [f"{t} a", f"{t} b", f"{t} c"]
    assert (await client.get("/automations", params={"sort_by": "nope"})).status_code == 422


async def test_security_events_sort_and_bad_sort(client, db_session, make_user, authenticate_as):
    t = _tok()
    for ip in ("192.0.2.3", "192.0.2.1", "192.0.2.2"):
        db_session.add(SecurityEvent(event_type="login", outcome="failure", username=t, ip=ip))
    await db_session.commit()
    authenticate_as(await make_user(role="admin"))
    r = (await client.get("/admin/security/events", params={"q": t, "sort_by": "ip", "sort_dir": "asc"})).json()
    assert [e["ip"] for e in r["items"]] == ["192.0.2.1", "192.0.2.2", "192.0.2.3"]
    assert (await client.get("/admin/security/events", params={"sort_by": "password"})).status_code == 422
