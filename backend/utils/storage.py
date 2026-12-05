import asyncio
import os
import time
import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError, EndpointConnectionError, BotoCoreError
from typing import Optional
import io

import logging

logger = logging.getLogger(__name__)

class StorageService:
    def __init__(self):
        self.endpoint = os.getenv("S3_ENDPOINT") or "seaweedfs:8333"
        self.access_key = os.getenv("S3_ACCESS_KEY") or "redwire"
        self.secret_key = os.getenv("S3_SECRET_KEY") or ""
        self.bucket_name = os.getenv("S3_BUCKET") or "redwire-evidence"
        self.secure = (os.getenv("S3_SECURE") or "false").lower() == "true"
        
        # SigV4 and path-style explicitly: one host, no bucket DNS, and no
        # legacy SigV2 (which botocore still picks for some S3 calls when
        # left to its default, and which SeaweedFS refuses).
        self.s3 = boto3.client(
            's3',
            endpoint_url=f"{'https' if self.secure else 'http'}://{self.endpoint}",
            aws_access_key_id=self.access_key,
            aws_secret_access_key=self.secret_key,
            region_name='us-east-1',  # the store ignores it; SigV4 needs one
            config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

        self._ensure_bucket_exists()

    def _ensure_bucket_exists(self):
        """Ensure the configured bucket exists in the object store.

        Three failure classes we split on:
          - Bucket doesn't exist yet → create it.
          - The store rejects our credentials (403 / AccessDenied /
            InvalidAccessKeyId / SignatureDoesNotMatch) → persistent,
            no point retrying. Fail loud on startup so the operator
            sees the mismatch immediately rather than only when
            someone tries to upload evidence and every request 500s.
          - Transient (endpoint unreachable, network hiccup, store
            still finalising its root credential after volume init)
            → retry with backoff.

        Previously this printed non-404 errors and swallowed them,
        letting the backend boot with a broken storage layer — every
        subsequent upload then failed with HTTP 500 wrapping an object-store
        error that pointed nowhere useful. Prefer crash-loop with a
        clear message over silent-broken."""
        # 403-shaped codes from S3 stores indicating creds don't
        # match. Retrying with the same creds won't help.
        CRED_MISMATCH = {
            'AccessDenied', 'InvalidAccessKeyId',
            'SignatureDoesNotMatch', '403',
        }
        attempts = 6
        delay = 1
        last_error: Optional[str] = None
        for attempt in range(1, attempts + 1):
            try:
                self.s3.head_bucket(Bucket=self.bucket_name)
                return
            except ClientError as e:
                code = e.response.get('Error', {}).get('Code', '')
                last_error = code
                if code in ('404', 'NoSuchBucket', 'NotFound'):
                    try:
                        logger.info(f"Creating bucket: {self.bucket_name}")
                        self.s3.create_bucket(Bucket=self.bucket_name)
                        return
                    except ClientError as ce:
                        if ce.response.get('Error', {}).get('Code') == 'BucketAlreadyOwnedByYou':
                            return
                        raise
                if code in CRED_MISMATCH:
                    raise RuntimeError(
                        f"The object store rejected the backend's credentials ({code}). "
                        f"The backend and the seaweedfs container both take "
                        f"S3_ACCESS_KEY / S3_SECRET_KEY from .env; recreate both "
                        f"after changing them: `docker compose up -d seaweedfs backend`."
                    )
                logger.warning(f"Bucket check failed (attempt {attempt}/{attempts}): "
                      f"{code} — retrying in {delay}s")
            except (EndpointConnectionError, BotoCoreError) as e:
                last_error = type(e).__name__
                logger.warning(f"Object store unreachable (attempt {attempt}/{attempts}): "
                      f"{last_error} — retrying in {delay}s")
            time.sleep(delay)
            delay = min(delay * 2, 15)

        raise RuntimeError(
            f"Could not verify or create bucket '{self.bucket_name}' after "
            f"{attempts} attempts (last error: {last_error}). Check "
            f"S3_ENDPOINT and that the object store (seaweedfs) is running "
            f"and reachable from the backend."
        )

    async def upload_file(self, file_content: bytes, filename: str, content_type: Optional[str] = None) -> str:
        """Upload a file to the object store and return its storage key/path."""
        extra_args = {}
        if content_type:
            extra_args['ContentType'] = content_type
            
        file_obj = io.BytesIO(file_content)
        # boto3 is synchronous; every network call goes to a worker thread so
        # a large transfer doesn't stall this worker's event loop (and with it
        # every other request, WebSocket and background task on the worker).
        await asyncio.to_thread(
            self.s3.upload_fileobj,
            file_obj,
            self.bucket_name,
            filename,
            ExtraArgs=extra_args,
        )
        return filename

    async def download_file(self, filename: str) -> bytes:
        """Download a file from the object store."""
        file_obj = io.BytesIO()
        await asyncio.to_thread(self.s3.download_fileobj, self.bucket_name, filename, file_obj)
        return file_obj.getvalue()

    async def delete_file(self, filename: str):
        """Delete a file from the object store."""
        await asyncio.to_thread(self.s3.delete_object, Bucket=self.bucket_name, Key=filename)

    async def head_object(self, filename: str) -> Optional[dict]:
        """Return object metadata (size, etag, last-modified, content-type)
        without downloading the body. Returns ``None`` when the object
        doesn't exist.

        Used at the evidence-export size cap to cross-check the recorded
        ``Evidence.file_size`` against the actual object size — an
        operator with direct object-store access could have swapped in a
        larger file after upload (GHSA-q8q6-22jx-7rjj follow-up)."""
        try:
            resp = await asyncio.to_thread(self.s3.head_object, Bucket=self.bucket_name, Key=filename)
            return {
                "size": resp.get("ContentLength"),
                "etag": resp.get("ETag"),
                "last_modified": resp.get("LastModified"),
                "content_type": resp.get("ContentType"),
            }
        except ClientError as e:
            # 404 / NoSuchKey: the object isn't there. Anything else is
            # logged; either way "we can't verify" is the answer callers want.
            if e.response.get("Error", {}).get("Code") not in ("404", "NoSuchKey", "NotFound"):
                logger.warning("storage: head_object %s failed: %s", filename, e)
            return None
        except Exception:
            logger.warning("storage: head_object %s failed", filename, exc_info=True)
            return None

    async def get_file_stream(self, filename: str, chunk_size: int = 64 * 1024):
        """Stream a file from the object store as an async iterator of chunks, each read
        in a worker thread. A missing key raises here, before any bytes."""
        response = await asyncio.to_thread(self.s3.get_object, Bucket=self.bucket_name, Key=filename)
        body = response['Body']

        async def _chunks():
            try:
                while True:
                    chunk = await asyncio.to_thread(body.read, chunk_size)
                    if not chunk:
                        break
                    yield chunk
            finally:
                body.close()
        return _chunks()

storage_service = StorageService()
