"""One masking contract for secrets in settings APIs (utils/secret_mask):
a set secret reads back as ``••••••••`` with none of its characters, and the
mask submitted back keeps the stored value instead of being saved."""

from __future__ import annotations
from sqlalchemy import select
from utils.secret_mask import (
    MASKED_SECRET,
    is_masked,
    mask_certificate,
    mask_secret,
    submitted_secret,
)


SMTP_PW = "smtp-Pa55word-xyz"
AI_KEY = "sk-live-0123456789abcdefWXYZ"


def test_helpers():
    assert mask_secret("abc") == MASKED_SECRET and mask_secret("") == "" and mask_secret(None) == ""
    assert is_masked(MASKED_SECRET) and not is_masked("plain") and not is_masked(None)
    assert submitted_secret(None) is None and submitted_secret(MASKED_SECRET) is None
    assert submitted_secret("") == "" and submitted_secret("new") == "new"
    pem = "-----BEGIN CERTIFICATE-----\nMIIB...\n-----END CERTIFICATE-----"
    assert mask_certificate(pem).startswith("----") and is_masked(mask_certificate(pem))


async def test_smtp_masked_password_round_trip_keeps_the_password(client, db_session, make_user, authenticate_as):
    from models.auth_settings import AuthSetting
    authenticate_as(await make_user(role="admin"))
    body = {"enabled": True, "host": "smtp.example.com", "port": 587, "username": "u",
            "password": SMTP_PW, "from_email": "r@example.com", "from_name": "RW", "use_tls": True}
    assert (await client.put("/admin/auth-settings/smtp", json=body)).status_code == 200
    got = (await client.get("/admin/auth-settings/smtp")).json()["smtp"]
    assert got["password"] == MASKED_SECRET

    # An API client's read-modify-write sends the mask back: the password stays.
    assert (await client.put("/admin/auth-settings/smtp", json={**got, "port": 2525})).status_code == 200
    row = (await db_session.execute(select(AuthSetting).where(AuthSetting.key == "smtp_password")
                                    .execution_options(populate_existing=True))).scalar_one()
    assert row.value == SMTP_PW


async def test_ai_key_shows_no_characters_and_mask_keeps_it(client, db_session, make_user, authenticate_as):
    from routers.ai import _get_ai_settings
    authenticate_as(await make_user(role="admin"))
    assert (await client.put("/ai/settings", json={"ai_api_key": AI_KEY})).status_code == 200
    r = await client.get("/ai/settings")
    assert r.json()["ai_api_key"] == MASKED_SECRET
    assert AI_KEY[:4] not in r.text and AI_KEY[-4:] not in r.text
    assert (await client.put("/ai/settings", json={"ai_api_key": MASKED_SECRET, "ai_default_model": "m"})).status_code == 200
    assert (await _get_ai_settings(db_session))["ai_api_key"] == AI_KEY


async def test_ldap_bind_password_is_fully_masked(client, db_session, make_user, authenticate_as):
    from models.auth_settings import AuthSetting
    db_session.add(AuthSetting(key="ldap_bind_password", value="Sup3rSecretBindPw"))
    await db_session.flush()
    admin = await make_user(role="admin")
    authenticate_as(admin)

    r = await client.get("/admin/auth-settings")

    assert r.status_code == 200, r.text
    masked = r.json()["ldap"]["bind_password"]
    assert masked and "Sup3" not in masked and "dPw" not in masked


async def test_auth_setting_upsert_is_atomic_and_encrypted(db_session):
    from sqlalchemy import text
    from models.auth_settings import AuthSetting, set_auth_setting
    await set_auth_setting(db_session, "smtp_password", "s3cret", None, is_encrypted=True)
    await set_auth_setting(db_session, "smtp_password", "rotated", None, is_encrypted=True)  # no PK error
    await db_session.commit()
    row = (await db_session.execute(select(AuthSetting).where(AuthSetting.key == "smtp_password"))).scalar_one()
    await db_session.refresh(row)
    assert row.value == "rotated" and row.is_encrypted
    raw = (await db_session.execute(text("SELECT value FROM auth_settings WHERE key = 'smtp_password'"))).scalar_one()
    assert "rotated" not in raw, "the upsert must still go through EncryptedText"
