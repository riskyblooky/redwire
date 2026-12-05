"""SAML setup edge cases: an unset SP entity id falls back to the metadata
URL instead of an empty entityId, and a missing python3-saml gives
(None, None) — not a bare None the login route fails to unpack."""

from __future__ import annotations
from auth import saml_auth


def test_blank_sp_entity_id_falls_back():
    s = saml_auth.get_saml_settings({"sp_entity_id": ""})
    assert s["sp"]["entityId"].endswith("/auth/saml/metadata")


def test_missing_library_returns_a_pair(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "onelogin.saml2.auth", None)   # import -> ImportError
    assert saml_auth.build_saml_request_url({}) == (None, None)


async def _saml_login_cookie(client, db_session, monkeypatch, base_url):
    import routers.auth as auth_router
    from models.auth_settings import AuthSetting
    db_session.add(AuthSetting(key="saml_enabled", value="true", is_encrypted=False))
    await db_session.flush()
    monkeypatch.setattr(auth_router, "build_saml_request_url",
                        lambda cfg, return_to: ("https://idp.example/sso?SAMLRequest=x", "ONELOGIN_req1"))
    r = await client.get(f"{base_url}/auth/saml/login", follow_redirects=False)
    assert r.status_code in (302, 307), r.text
    return r.headers["set-cookie"].lower()


async def test_saml_request_cookie_is_samesite_none_over_https(client, db_session, monkeypatch):
    cookie = await _saml_login_cookie(client, db_session, monkeypatch, "https://redwire.example")
    assert "saml_request_id=" in cookie and "samesite=none" in cookie and "secure" in cookie


async def test_saml_request_cookie_stays_lax_over_http(client, db_session, monkeypatch):
    cookie = await _saml_login_cookie(client, db_session, monkeypatch, "http://localhost")
    assert "samesite=lax" in cookie and "secure" not in cookie


async def test_saml_jit_username(db_session, make_user):
    from routers.auth import _saml_jit_username
    await make_user(username="jane.doe")
    assert await _saml_jit_username(db_session, "Jane.Doe") == "jane.doe-2"
    assert await _saml_jit_username(db_session, "ａｌｉｃｅ") == "alice"
    assert await _saml_jit_username(db_session, "bob smith/../x") == "bob-smith-..-x"
    assert await _saml_jit_username(db_session, "!!") == "saml-user"
