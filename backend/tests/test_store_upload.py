"""store_upload: one way to put an upload in object storage. The key is
``[prefix/]{uuid}{ext}`` with only a plain extension kept, and the content
type comes from that extension, never the client's header (intel used to
store the header verbatim)."""

from __future__ import annotations

import io
import re

import pytest

from utils.uploads import storage_key


@pytest.mark.parametrize("name,ext", [
    ("report.PDF", ".pdf"), ("a.tar.gz", ".gz"), ("noext", ""), (None, ""),
    ("x.ph p", ""), ('evil".html"', ""), ("x." + "a" * 11, ""), ("../../etc/passwd.txt", ".txt"),
])
def test_key_keeps_only_a_plain_extension(name, ext):
    key = storage_key(name, "intel/i1")
    assert re.fullmatch(r"intel/i1/[0-9a-f-]{36}" + re.escape(ext), key), key


def test_key_without_prefix_is_bare():
    assert re.fullmatch(r"[0-9a-f-]{36}\.png", storage_key("shot.png"))


@pytest.fixture
def uploads(monkeypatch):
    from utils.storage import storage_service
    seen = {}

    async def fake_upload(content, name, content_type=None):
        seen[name] = content_type
        return name
    monkeypatch.setattr(storage_service, "upload_file", fake_upload)
    return seen


async def test_intel_attachment_type_comes_from_the_extension(client, db_session, make_user, authenticate_as, uploads):
    from sqlalchemy import select
    from models.intel_attachment import IntelAttachment
    authenticate_as(await make_user(role="admin"))
    iid = (await client.post("/intel/items", json={"title": "t"})).json()["id"]
    files = [("files", ("page.html", io.BytesIO(b"<script>1</script>"), "image/png")),
             ("files", ("notes.txt", io.BytesIO(b"hi"), "text/html"))]
    r = await client.post(f"/intel/items/{iid}/attachments", files=files)
    assert r.status_code == 201, r.text
    rows = {a.original_filename: a for a in (await db_session.execute(
        select(IntelAttachment).where(IntelAttachment.intel_item_id == iid))).scalars()}
    assert rows["notes.txt"].mime_type == "text/plain"
    assert rows["page.html"].mime_type == "text/html"  # from .html, not the claimed image/png
    for a in rows.values():
        assert a.filename.startswith(f"intel/{iid}/") and uploads[a.filename] == a.mime_type
