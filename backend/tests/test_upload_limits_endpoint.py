"""GET /upload-limits reports the caps the upload handlers enforce (they're
env-tunable), so the browser's early check uses the real limit."""

from __future__ import annotations


async def test_reports_the_enforced_caps(client, make_user, authenticate_as, monkeypatch):
    from utils import uploads
    monkeypatch.setattr(uploads, "MAX_EVIDENCE_BYTES", 500 * 1024 * 1024)
    authenticate_as(await make_user())
    r = await client.get("/upload-limits")
    assert r.status_code == 200, r.text
    assert r.json() == {"evidence": 500 * 1024 * 1024,
                        "intel_attachment": uploads.MAX_INTEL_ATTACHMENT_BYTES,
                        "vault_file": uploads.MAX_VAULT_FILE_BYTES}


async def test_needs_a_session(client):
    assert (await client.get("/upload-limits")).status_code == 401
