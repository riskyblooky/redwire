"""Profile photos are kept in the object store and served from it by the
authenticated /uploads route; the column keeps its uploads/... form."""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
U1 = "39518152-012f-48c3-a2db-e79af87306a6"
U2 = "cf0636a1-c1a2-4242-a060-49e592257187"


@pytest.mark.parametrize("value, key", [
    (f"uploads/profile_photos/{U1}.png", f"profile_photos/{U1}.png"),
    (f"/uploads/profile_photos/{U1}_{U2}.jpeg", f"profile_photos/{U1}_{U2}.jpeg"),
    (f"profile_photos/{U1}.webp", f"profile_photos/{U1}.webp"),
    (f"uploads/profile_photos/../{U1}.png", None),
    (f"uploads/profile_photos/{U1}.html", None),
    ("uploads/wordlists/x.txt", None),
    ("uploads/vault/x.png", None),
    ("", None),
    (None, None),
])
def test_photo_key(value, key):
    from utils.profile_photos import photo_key
    assert photo_key(value) == key


@pytest.fixture
def store(monkeypatch):
    """An in-memory object store behind storage_service."""
    from utils.storage import storage_service
    objects: dict[str, tuple[bytes, str]] = {}

    async def upload(body, key, content_type=None):
        objects[key] = (body, content_type)
        return key

    async def delete(key):
        objects.pop(key, None)

    async def stream(key):
        if key not in objects:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
        body = objects[key][0]

        async def gen():
            yield body
        return gen()

    monkeypatch.setattr(storage_service, "upload_file", upload)
    monkeypatch.setattr(storage_service, "delete_file", delete)
    monkeypatch.setattr(storage_service, "get_file_stream", stream)
    return objects


async def test_upload_stores_the_photo_and_replaces_the_old_one(client, db_session, make_user, authenticate_as, store):
    user = await make_user(role="operator")
    authenticate_as(user)

    r = await client.post("/users/me/photo", files={"file": ("me.gif", PNG, "image/gif")})
    assert r.status_code == 200, r.text
    first = r.json()["profile_photo"]
    assert first.startswith("uploads/profile_photos/") and first.endswith(".png")  # sniffed, not claimed
    key = first[len("uploads/"):]
    assert store[key] == (PNG, "image/png")

    got = await client.get(f"/{first}")
    assert got.status_code == 200 and got.content == PNG
    assert got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert got.headers["content-disposition"].startswith("attachment;")

    r = await client.post("/users/me/photo", files={"file": ("me2.png", PNG + b"2", "image/png")})
    second = r.json()["profile_photo"]
    assert second != first
    assert key not in store and second[len("uploads/"):] in store  # old one deleted after commit


async def test_not_an_image_is_refused_and_nothing_stored(client, make_user, authenticate_as, store):
    authenticate_as(await make_user(role="operator"))
    r = await client.post("/users/me/photo", files={"file": ("x.png", b"<html>", "image/png")})
    assert r.status_code == 400 and store == {}


async def test_uploads_route_serves_only_photo_keys(client, make_user, authenticate_as, store):
    authenticate_as(await make_user(role="operator"))
    store[f"wordlists/{U1}.png"] = (b"x", "image/png")
    for path in (f"/uploads/profile_photos/{U1}.png",          # missing
                 f"/uploads/wordlists/{U1}.png",               # not a photo key
                 "/uploads/..%2f..%2fmain.py",
                 f"/uploads/profile_photos/{U1}.html"):
        assert (await client.get(path)).status_code == 404, path


async def test_uploads_route_needs_a_session(client, store):
    store[f"profile_photos/{U1}.png"] = (PNG, "image/png")
    assert (await client.get(f"/uploads/profile_photos/{U1}.png")).status_code == 401


def test_migration_picks_up_only_photo_files(tmp_path, monkeypatch):
    import migrate_storage
    d = tmp_path / "uploads" / "profile_photos"
    d.mkdir(parents=True)
    (d / f"{U1}.png").write_bytes(PNG)
    (d / f"{U1}_{U2}.jpg").write_bytes(b"\xff\xd8\xff")
    (d / "notes.html").write_bytes(b"<x>")
    monkeypatch.chdir(tmp_path)
    photos, other = migrate_storage._local_photos()
    assert set(photos) == {f"profile_photos/{U1}.png", f"profile_photos/{U1}_{U2}.jpg"}
    assert photos[f"profile_photos/{U1}.png"][1] == len(PNG)
    assert other == ["notes.html"]
