"""Write-response contract (1.9.8, API uniformity chunk 1):

- every DELETE answers 204 with no body;
- links: POST /{a}/{id}/{b}/{b_id} -> 204, a repeat -> 409 "Already linked",
  DELETE -> 204, and no link takes its target in a body;
- success bodies never use ``detail`` (the error key).
"""

from __future__ import annotations

import ast
import re
import uuid
from pathlib import Path

from fastapi.routing import APIRoute

from tests.factories import _make_engagement, _make_finding

BACKEND = Path(__file__).resolve().parent.parent
LINK_SEGMENTS = ("findings", "testcases", "assets", "vault-items", "cleanup-artifacts")
LINK_PATH = re.compile(r"^/(?:notes|findings|testcases|assets|vault|cleanup-artifacts)/\{\w+\}/(%s)/\{\w+\}$" % "|".join(LINK_SEGMENTS))


def _routes():
    from main import app
    return [r for r in app.routes if isinstance(r, APIRoute)]


def test_every_delete_is_204():
    bad = [f"{r.path}" for r in _routes() if "DELETE" in r.methods and r.status_code != 204]
    assert not bad, f"DELETE must answer 204 with no body: {bad}"


def test_link_routes_are_204():
    links = [r for r in _routes() if LINK_PATH.match(r.path) and r.methods & {"POST", "DELETE"}]
    assert len(links) >= 40, len(links)
    bad = [f"{sorted(r.methods)} {r.path}" for r in links if r.status_code != 204]
    assert not bad, bad


def test_no_success_body_uses_the_error_key():
    hits = []
    for p in list((BACKEND / "routers").glob("*.py")) + list((BACKEND / "plugins").glob("*/router.py")):
        for fn in ast.walk(ast.parse(p.read_text())):
            is_route = isinstance(fn, ast.AsyncFunctionDef | ast.FunctionDef) and any(
                isinstance(d, ast.Call) and getattr(d.func, "attr", "") in ("get", "post", "put", "patch", "delete")
                for d in fn.decorator_list)
            if not is_route:
                continue
            for node in ast.walk(fn):
                if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
                    keys = [k.value for k in node.value.keys if isinstance(k, ast.Constant)]
                    if "detail" in keys:
                        hits.append(f"{p.name}:{node.lineno}")
    assert not hits, f"'detail' is the error key: {hits}"


async def test_vault_side_link_conflicts_like_the_finding_side(client, db_session, make_user, authenticate_as):
    from models.vault import VaultItem
    e = await _make_engagement(db_session)
    f = await _make_finding(db_session, e)
    v = VaultItem(id=str(uuid.uuid4()), engagement_id=e.id, name="creds", item_type="CREDENTIAL")
    db_session.add(v)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    r = await client.post(f"/vault/{v.id}/findings/{f.id}")
    assert r.status_code == 204 and r.content == b""
    assert (await client.post(f"/vault/{v.id}/findings/{f.id}")).status_code == 409
    assert (await client.post(f"/findings/{f.id}/vault-items/{v.id}")).status_code == 409


async def test_testcase_asset_link_and_ports(client, db_session, make_user, authenticate_as):
    from models.asset import Asset
    from models.associations import TestCaseAsset
    from models.testcase import TestCase
    from sqlalchemy import select
    e = await _make_engagement(db_session)
    a = Asset(id=str(uuid.uuid4()), engagement_id=e.id, name="dc01", asset_type="HOST", identifier="10.0.0.1")
    t = TestCase(id=str(uuid.uuid4()), engagement_id=e.id, title="T", category="Recon", description="d")
    from models.asset_port import AssetPort
    db_session.add_all([a, t])
    await db_session.flush()
    p1 = AssetPort(id=str(uuid.uuid4()), asset_id=a.id, port_number=80)
    p2 = AssetPort(id=str(uuid.uuid4()), asset_id=a.id, port_number=443)
    db_session.add_all([p1, p2])
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    base = f"/testcases/{t.id}/assets/{a.id}"
    assert (await client.put(base, json={"port_ids": [p1.id]})).status_code == 404, "not linked yet"
    assert (await client.post(base, json={"port_ids": [p1.id, p1.id]})).status_code == 204
    assert (await client.post(base)).status_code == 409
    assert (await client.put(base, json={"port_ids": [p2.id, "not-this-assets-port"]})).status_code == 204
    link = (await db_session.execute(select(TestCaseAsset).where(TestCaseAsset.testcase_id == t.id))).scalar_one()
    await db_session.refresh(link)
    assert link.port_ids == [p2.id], "only the asset's own ports are kept"
    assert (await client.delete(base)).status_code == 204


async def test_intel_links_take_the_target_in_the_path(client, db_session, make_user, authenticate_as):
    from models.intel_item import IntelItem
    e = await _make_engagement(db_session)
    f = await _make_finding(db_session, e)
    item = IntelItem(id=str(uuid.uuid4()), title="CVE-2099-0002")
    db_session.add(item)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    url = f"/intel/items/{item.id}/links/finding/{f.id}"
    assert (await client.post(url)).status_code == 204
    assert (await client.post(url)).status_code == 409
    assert (await client.delete(url)).status_code == 204
    assert (await client.post(f"/intel/items/{item.id}/links/bogus/{f.id}")).status_code == 422
