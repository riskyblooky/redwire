"""Who may reach the plugin endpoints and plugin lookups."""

from __future__ import annotations
import pytest
from tests.factories import _assign, _make_engagement, _make_engagement_role


@pytest.mark.parametrize("path", ["/plugins", "/plugins/some-plugin"])
async def test_plugin_endpoints_refuse_non_admins(path, client, make_user, authenticate_as):
    authenticate_as(await make_user(role="operator"))
    assert (await client.get(path)).status_code == 403


async def test_plugin_list_open_to_admins(client, make_user, authenticate_as):
    authenticate_as(await make_user(role="admin"))
    assert (await client.get("/plugins")).status_code == 200


@pytest.fixture
def shared_session(db_session):
    class _Ctx:
        async def __aenter__(self):
            return db_session

        async def __aexit__(self, *exc):
            return False
    return lambda: _Ctx()


@pytest.mark.parametrize("module", ["plugins.servicenow_cmdb.router", "plugins.shodan_enricher.router"])
async def test_plugin_lookup_gate(module, db_session, make_user, shared_session, monkeypatch):
    import importlib
    from fastapi import HTTPException
    mod = importlib.import_module(module)
    monkeypatch.setattr(mod, "AsyncSessionLocal", shared_session)
    viewer = await make_user(role="operator")
    await _assign(db_session, viewer, await _make_engagement(db_session),
                  await _make_engagement_role(db_session, ["asset_view"]))
    with pytest.raises(HTTPException) as e:
        await mod.require_lookup_access(viewer)
    assert e.value.status_code == 403
    doer = await make_user(role="operator")
    await _assign(db_session, doer, await _make_engagement(db_session),
                  await _make_engagement_role(db_session, ["asset_create"]))
    await mod.require_lookup_access(doer)  # no raise
