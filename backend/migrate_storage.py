"""One-off move to the SeaweedFS object store (1.9.10).

Copies every object from the pre-1.9.10 MinIO bucket, and every profile photo
from the local ``uploads/profile_photos`` directory, into the store the
backend is configured for (S3_*). Then lists both sides and compares them:
the run succeeds only when every source object and photo is in the store
with the same size.

deploy_server.sh runs it once, with the old MinIO data served by the
``minio-legacy`` compose service. By hand:

    docker compose --profile migrate-storage up -d minio-legacy
    docker compose run --rm --no-deps backend python migrate_storage.py
    docker compose --profile migrate-storage rm -sf minio-legacy

Safe to rerun: an object already in the store with the same size is skipped.
Nothing is deleted on either side; the minio_data volume and the photo files
stay until you remove them.

    --source minio-legacy:9000   where the old MinIO answers
    --no-minio                   copy the profile photos only
    --verify-only                compare, copy nothing
"""

from __future__ import annotations

import argparse
import os
import sys

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError

from utils.profile_photos import MIME_BY_EXT, photo_key
from utils.storage import storage_service

PHOTO_DIR = "uploads/profile_photos"


def _listing(s3, bucket: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket):
        for obj in page.get("Contents", []):
            out[obj["Key"]] = obj["Size"]
    return out


def _source_client(endpoint: str):
    return boto3.client(
        "s3",
        endpoint_url=f"http://{endpoint}",
        aws_access_key_id=os.getenv("MINIO_ROOT_USER") or "minioadmin",
        aws_secret_access_key=os.getenv("MINIO_ROOT_PASSWORD") or "minioadmin",
        region_name="us-east-1",
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _local_photos() -> tuple[dict[str, tuple[str, int]], list[str]]:
    """{key: (path, size)} for the photo files on disk, and the names that
    aren't photos (left where they are)."""
    photos: dict[str, tuple[str, int]] = {}
    other: list[str] = []
    if os.path.isdir(PHOTO_DIR):
        for name in sorted(os.listdir(PHOTO_DIR)):
            path = os.path.join(PHOTO_DIR, name)
            key = photo_key(f"profile_photos/{name}")
            if key and os.path.isfile(path):
                photos[key] = (path, os.path.getsize(path))
            else:
                other.append(name)
    return photos, other


def _mb(n: int) -> str:
    return f"{n / 1048576:.1f} MB"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--source", default="minio-legacy:9000")
    ap.add_argument("--no-minio", action="store_true")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()

    dst, bucket = storage_service.s3, storage_service.bucket_name
    have = _listing(dst, bucket)

    want: dict[str, int] = {}
    if not args.no_minio:
        src = _source_client(args.source)
        src_bucket = os.getenv("MINIO_BUCKET") or bucket
        try:
            want = _listing(src, src_bucket)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") != "NoSuchBucket":
                raise
            print(f"MinIO has no bucket '{src_bucket}': nothing to copy from it.")
        print(f"MinIO:  {len(want)} objects, {_mb(sum(want.values()))}")
    photos, other = _local_photos()
    print(f"Photos: {len(photos)} files, {_mb(sum(s for _, s in photos.values()))}"
          + (f" ({len(other)} other files in {PHOTO_DIR} left alone)" if other else ""))
    clash = set(want) & set(photos)
    if clash:
        print(f"Both MinIO and the photo directory have {sorted(clash)[:3]}...; refusing to guess.")
        return 1

    if not args.verify_only:
        copied = skipped = 0
        for key, size in want.items():
            if have.get(key) == size:
                skipped += 1
                continue
            obj = src.get_object(Bucket=src_bucket, Key=key)
            dst.upload_fileobj(obj["Body"], bucket, key, ExtraArgs={
                "ContentType": obj.get("ContentType") or "application/octet-stream"})
            copied += 1
            if copied % 100 == 0:
                print(f"  ... {copied} copied")
        for key, (path, size) in photos.items():
            if have.get(key) == size:
                skipped += 1
                continue
            dst.upload_file(path, bucket, key, ExtraArgs={
                "ContentType": MIME_BY_EXT[os.path.splitext(key)[1]]})
            copied += 1
        print(f"Copied {copied}, already there {skipped}.")
        have = _listing(dst, bucket)

    expected = dict(want)
    expected.update({k: s for k, (_, s) in photos.items()})
    missing = [k for k in expected if k not in have]
    wrong = [k for k in expected if k in have and have[k] != expected[k]]
    matched = len(expected) - len(missing) - len(wrong)
    print(f"Store:  {len(have)} objects, {_mb(sum(have.values()))}; "
          f"{matched}/{len(expected)} source objects present with the same size "
          f"({_mb(sum(s for k, s in expected.items() if have.get(k) == s))} of {_mb(sum(expected.values()))}).")
    for label, keys in (("missing", missing), ("size differs", wrong)):
        for k in keys[:20]:
            print(f"  {label}: {k}")
        if len(keys) > 20:
            print(f"  ... and {len(keys) - 20} more {label}")
    if missing or wrong:
        print("NOT COMPLETE: rerun to copy the rest; the source data is untouched.")
        return 1
    print("OK: every object and photo is in the store.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
