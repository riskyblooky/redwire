"""A saved write stays a success when its follow-up notification fails
(1.9.8): the notification is best-effort, not a second commit that can turn
a saved finding / engagement update into a 500."""

from __future__ import annotations

from sqlalchemy import select

from tests.test_authz_boundaries import _make_engagement


def _boom(*a, **k):
    raise RuntimeError("notification backend down")


async def test_create_finding_survives_notification_failure(client, db_session, make_user, authenticate_as, monkeypatch):
    from models.finding import Finding
    from utils import collaboration
    monkeypatch.setattr(collaboration, "notify_engagement_users", _boom)
    e = await _make_engagement(db_session)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    r = await client.post("/findings", json={"engagement_id": e.id, "title": "kept", "severity": "LOW",
                                             "description": "d"})
    assert r.status_code in (200, 201), r.text
    assert (await db_session.execute(select(Finding).where(Finding.id == r.json()["id"]))).scalar_one()


async def test_engagement_status_change_survives_notification_failure(client, db_session, make_user, authenticate_as, monkeypatch):
    from utils import collaboration
    monkeypatch.setattr(collaboration, "notify_engagement_users", _boom)
    e = await _make_engagement(db_session)
    admin = await make_user(role="admin")
    await db_session.commit()
    authenticate_as(admin)
    r = await client.put(f"/engagements/{e.id}", json={"status": "SCOPING"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SCOPING"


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


def test_presigned_download_uses_a_safe_original_name(monkeypatch):
    from utils.storage import storage_service
    seen = {}

    class _S3:
        def generate_presigned_url(self, op, Params, ExpiresIn):
            seen.update(Params)
            return "http://x/y"
    monkeypatch.setattr(storage_service, "s3", _S3(), raising=False)
    storage_service.get_presigned_url("intel/i/k.pdf", download_name='rep"ort\r\n é.pdf')
    cd = seen["ResponseContentDisposition"]
    assert '"' not in cd.split('filename="', 1)[1].rstrip('"').split('";')[0]
    assert "\r" not in cd and "\n" not in cd
    assert "filename*=UTF-8''" in cd


async def test_intel_attachment_key_ignores_the_upload_filename(client, db_session, make_user, authenticate_as, monkeypatch):
    from models.intel_attachment import IntelAttachment
    from models.intel_item import IntelItem
    from utils import storage_tx
    async def _noop(*a, **k):
        return None
    monkeypatch.setattr(storage_tx, "upload", _noop)
    admin = await make_user(role="admin")
    item = IntelItem(title="t", created_by=admin.id)
    db_session.add(item)
    await db_session.commit()
    authenticate_as(admin)
    r = await client.post(f"/intel/items/{item.id}/attachments",
                          files={"files": ("../../a b\"c.txt", b"hello", "text/plain")})
    assert r.status_code in (200, 201), r.text
    att = (await db_session.execute(select(IntelAttachment).where(IntelAttachment.intel_item_id == item.id))).scalar_one()
    assert att.filename.startswith(f"intel/{item.id}/") and att.filename.endswith(".txt")
    assert ".." not in att.filename and " " not in att.filename and '"' not in att.filename
