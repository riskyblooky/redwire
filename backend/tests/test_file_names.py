"""User-supplied file names never reach response headers or object keys unsanitised."""

from __future__ import annotations
import uuid
from tests.factories import _make_engagement
from sqlalchemy import select


async def _vault_item(db, **fields):
    from models.vault import VaultItem
    eng = await _make_engagement(db)
    item = VaultItem(id=str(uuid.uuid4()), engagement_id=eng.id, name="v", **fields)
    db.add(item)
    await db.flush()
    return item


class TestContentDispositionSanitization:
    """The shared builder every download endpoint uses."""

    @staticmethod
    def _cd(raw):
        from utils.uploads import content_disposition_attachment
        return content_disposition_attachment(raw)

    def test_plain_ascii_passes_through(self):
        d = self._cd("report.pdf")
        assert 'filename="report.pdf"' in d
        assert "filename*=UTF-8''report.pdf" in d

    def test_quote_replaced_in_ascii_fallback(self):
        d = self._cd('cool"; X-Injected: yes; ".pdf')
        assert 'filename="cool_' in d
        assert "cool%22" in d

    def test_crlf_stripped(self):
        d = self._cd("evil.txt\r\nX-Injected: yes")
        assert "\r" not in d and "\n" not in d

    def test_utf8_filename_preserved_in_star_form(self):
        d = self._cd("отчёт.pdf")
        assert 'filename="' in d
        assert "%D0%BE" in d  # 'о' in UTF-8

    def test_empty_becomes_default(self):
        assert 'filename="download"' in self._cd("")


async def test_vault_download_header_is_sanitised(client, db_session, make_user, authenticate_as, monkeypatch):
    from routers import vault
    from utils.storage import storage_service

    async def _download(name):
        return b"payload"
    monkeypatch.setattr(storage_service, "download_file", _download)
    monkeypatch.setattr(vault, "should_log_vault_access", lambda *a: False)

    admin = await make_user(role="admin")
    item = await _vault_item(db_session, item_type="FILE", file_path="vault/x",
                             filename='evil".txt\r\nX-Injected: yes')
    authenticate_as(admin)

    r = await client.get(f"/vault/{item.id}/download")

    assert r.status_code == 200, r.text
    assert r.content == b"payload"
    assert "x-injected" not in r.headers
    cd = r.headers["content-disposition"]
    assert cd.startswith('attachment; filename="evil_.txtX-Injected: yes"')


def test_presigned_download_uses_a_safe_original_name(monkeypatch):
    from utils.storage import storage_service
    seen = {}

    class _S3:
        def generate_presigned_url(self, op, Params, ExpiresIn):
            seen.update(Params)
            return "http://x/y"
    monkeypatch.setattr(storage_service, "_presigner", _S3(), raising=False)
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


def test_presigned_urls_are_sigv4_and_signed_for_the_browser_host(monkeypatch):
    """SigV4 (stores other than MinIO refuse SigV2 links that carry a
    response-content-disposition), signed for MINIO_EXTERNAL_ENDPOINT: SigV4
    covers the host, so swapping it after signing would break the link."""
    from urllib.parse import parse_qs, urlparse
    from utils.storage import StorageService

    monkeypatch.setattr(StorageService, "_ensure_bucket_exists", lambda self: None)
    monkeypatch.setenv("MINIO_ENDPOINT", "store:8333")
    monkeypatch.setenv("MINIO_EXTERNAL_ENDPOINT", "files.example.test")
    url = urlparse(StorageService().get_presigned_url("e/1/report.pdf", download_name="Report.pdf"))
    q = parse_qs(url.query)
    assert url.netloc == "files.example.test" and url.path == "/redwire-evidence/e/1/report.pdf"
    assert q["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"] and "AWSAccessKeyId" not in q
    assert q["response-content-disposition"] == ['attachment; filename="Report.pdf"']
