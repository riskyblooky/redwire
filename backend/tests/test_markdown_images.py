"""Markdown image uploads: library vs engagement scope, write gate, size cap."""

from __future__ import annotations
import uuid
import pytest
from tests.factories import _assign, _make_engagement, _make_engagement_role
from models.engagement import Engagement


async def test_markdown_upload_needs_write(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    for perms, ok in ((["engagement_view", "finding_view"], False), (["engagement_view", "finding_edit"], True)):
        u = await make_user(role="operator")
        await _assign(db_session, u, eng, await _make_engagement_role(db_session, perms))
        authenticate_as(u)
        r = await client.post("/markdown-images", data={"engagement_id": eng.id},
                              files={"file": ("a.png", png, "image/png")})
        assert (r.status_code == 403) is (not ok), (perms, r.status_code, r.text)


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def mem_storage(monkeypatch):
    import routers.markdown_images as mi
    store: dict[str, bytes] = {}

    async def upload_file(body, key, content_type):
        store[key] = body

    async def download_file(key):
        return store[key]
    monkeypatch.setattr(mi.storage_service, "upload_file", upload_file)
    monkeypatch.setattr(mi.storage_service, "download_file", download_file)
    return store


async def _engagement(db, owner):
    eng = Engagement(id=str(uuid.uuid4()), name="Img Test", client_name="ACME",
                     engagement_type="external_pentest", created_by=owner.id)
    db.add(eng)
    await db.flush()
    return eng


async def test_library_image_upload_and_fetch_by_any_user(client, make_user, authenticate_as, mem_storage):
    author = await make_user(role="operator", username=f"lib_a_{uuid.uuid4().hex[:6]}")
    authenticate_as(author)
    up = await client.post("/markdown-images", data={"scope": "library"},
                           files={"file": ("shot.png", PNG, "image/png")})
    assert up.status_code == 201, up.text
    image_id = up.json()["id"]
    assert any(k.startswith("markdown/library/") for k in mem_storage)

    reader = await make_user(role="operator", username=f"lib_r_{uuid.uuid4().hex[:6]}")
    authenticate_as(reader)
    got = await client.get(f"/markdown-images/{image_id}")
    assert got.status_code == 200 and got.content == PNG


async def test_image_scope_validation(client, db_session, make_user, authenticate_as, mem_storage):
    admin = await make_user(role="admin", username=f"lib_ad_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    eng = await _engagement(db_session, admin)
    f = {"file": ("x.png", PNG, "image/png")}
    assert (await client.post("/markdown-images", files=f)).status_code == 400  # no engagement, no scope
    assert (await client.post("/markdown-images", data={"scope": "bogus"}, files=f)).status_code == 400
    assert (await client.post("/markdown-images", data={"scope": "library", "engagement_id": eng.id},
                              files=f)).status_code == 400


async def test_engagement_image_still_gated(client, db_session, make_user, authenticate_as, mem_storage):
    admin = await make_user(role="admin", username=f"eimg_ad_{uuid.uuid4().hex[:6]}")
    authenticate_as(admin)
    eng = await _engagement(db_session, admin)
    up = await client.post("/markdown-images", data={"engagement_id": eng.id},
                           files={"file": ("x.png", PNG, "image/png")})
    assert up.status_code == 201, up.text

    outsider = await make_user(role="operator", username=f"eimg_op_{uuid.uuid4().hex[:6]}")
    authenticate_as(outsider)
    assert (await client.get(f"/markdown-images/{up.json()['id']}")).status_code == 403


async def test_image_upload_reads_capped(client, make_user, authenticate_as, mem_storage, monkeypatch):
    """An oversized image is refused without reading it whole into memory."""
    from starlette.datastructures import UploadFile
    import routers.markdown_images as mi
    sizes = []
    real_read = UploadFile.read

    async def spy(self, size=-1):
        sizes.append(size)
        return await real_read(self, size)
    monkeypatch.setattr(UploadFile, "read", spy)
    monkeypatch.setattr(mi, "MAX_MARKDOWN_IMAGE_BYTES", 1024)
    authenticate_as(await make_user(role="operator", username=f"cap_{uuid.uuid4().hex[:6]}"))
    up = await client.post("/markdown-images", data={"scope": "library"},
                           files={"file": ("big.png", PNG + b"\0" * 200_000, "image/png")})
    assert up.status_code == 413
    assert sizes and all(s is not None and s > 0 for s in sizes), sizes
    assert not any(k.startswith("markdown/library/") and "big" in k for k in mem_storage)
