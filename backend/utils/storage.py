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
        self.endpoint = os.getenv("MINIO_ENDPOINT", "minio:9000")
        # Fall back to the internal endpoint when unset OR set to an
        # empty string. The compose file uses ``${VAR:-}`` which yields
        # "" when VAR isn't in .env — treat that as "not provided" so
        # presigned URLs come back with the internal `minio:9000` host
        # rather than a URL missing its authority (which is subtler
        # and worse to debug).
        self.external_endpoint = os.getenv("MINIO_EXTERNAL_ENDPOINT") or self.endpoint
        self.access_key = os.getenv("MINIO_ACCESS_KEY", "minioadmin")
        self.secret_key = os.getenv("MINIO_SECRET_KEY", "minioadmin")
        self.bucket_name = os.getenv("MINIO_BUCKET", "redwire-evidence")
        self.secure = os.getenv("MINIO_SECURE", "false").lower() == "true"
        
        # SigV4 everywhere, presigned URLs included: left to its default,
        # botocore presigns S3 GETs with legacy SigV2, which S3 stores other
        # than MinIO reject once a response-* override (our download filename)
        # is in the URL. Path-style: one host, no bucket DNS.
        def _client(endpoint):
            return boto3.client(
                's3',
                endpoint_url=f"{'https' if self.secure else 'http'}://{endpoint}",
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                region_name='us-east-1',  # the store ignores it; SigV4 needs one
                config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
            )
        self.s3 = _client(self.endpoint)
        # SigV4 signs the host, so a URL for the browser is signed for the
        # host the browser will use (signing makes no network call).
        self._presigner = _client(self.external_endpoint) if self.external_endpoint != self.endpoint else self.s3

        self._ensure_bucket_exists()

    def _ensure_bucket_exists(self):
        """Ensure the configured bucket exists in MinIO.

        Three failure classes we split on:
          - Bucket doesn't exist yet → create it.
          - MinIO rejects our credentials (403 / AccessDenied /
            InvalidAccessKeyId / SignatureDoesNotMatch) → persistent,
            no point retrying. Fail loud on startup so the operator
            sees the mismatch immediately rather than only when
            someone tries to upload evidence and every request 500s.
          - Transient (endpoint unreachable, network hiccup, MinIO
            still finalising its root credential after volume init)
            → retry with backoff.

        Previously this printed non-404 errors and swallowed them,
        letting the backend boot with a broken storage layer — every
        subsequent upload then failed with HTTP 500 wrapping a MinIO
        error that pointed nowhere useful. Prefer crash-loop with a
        clear message over silent-broken."""
        # 403-shaped codes from AWS S3 / MinIO indicating creds don't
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
                        f"MinIO rejected the backend's credentials ({code}). "
                        f"MINIO_ACCESS_KEY / MINIO_SECRET_KEY in .env do not "
                        f"match the MinIO container's root user. If .env was "
                        f"regenerated after a prior deploy, the minio_data "
                        f"volume still carries the old root credential — "
                        f"either restore .env to match, or wipe the minio "
                        f"volume so it re-inits under the current .env: "
                        f"`docker compose rm -sf minio && docker volume rm "
                        f"redwire_minio_data && docker compose up -d minio`. "
                        f"(Do NOT run `docker compose down -v` — that removes "
                        f"the postgres volume too.)"
                    )
                logger.warning(f"Bucket check failed (attempt {attempt}/{attempts}): "
                      f"{code} — retrying in {delay}s")
            except (EndpointConnectionError, BotoCoreError) as e:
                last_error = type(e).__name__
                logger.warning(f"MinIO unreachable (attempt {attempt}/{attempts}): "
                      f"{last_error} — retrying in {delay}s")
            time.sleep(delay)
            delay = min(delay * 2, 15)

        raise RuntimeError(
            f"Could not verify or create bucket '{self.bucket_name}' after "
            f"{attempts} attempts (last error: {last_error}). Check "
            f"MINIO_ENDPOINT and that the MinIO container is running and "
            f"reachable from the backend."
        )

    async def upload_file(self, file_content: bytes, filename: str, content_type: Optional[str] = None) -> str:
        """Upload a file to MinIO and return its storage key/path."""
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
        """Download a file from MinIO."""
        file_obj = io.BytesIO()
        await asyncio.to_thread(self.s3.download_fileobj, self.bucket_name, filename, file_obj)
        return file_obj.getvalue()

    async def delete_file(self, filename: str):
        """Delete a file from MinIO."""
        await asyncio.to_thread(self.s3.delete_object, Bucket=self.bucket_name, Key=filename)

    async def head_object(self, filename: str) -> Optional[dict]:
        """Return object metadata (size, etag, last-modified, content-type)
        without downloading the body. Returns ``None`` when the object
        doesn't exist.

        Used at the evidence-export size cap to cross-check the recorded
        ``Evidence.file_size`` against the actual object size — an
        operator with direct MinIO access could have swapped in a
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

    def get_presigned_url(self, filename: str, expires_in: int = 3600, download_name: str | None = None) -> str:
        """Generate a presigned URL for a file.

        GHSA-h77m-pjqc-5cm3: force ``Content-Disposition: attachment`` on
        the presigned response so MinIO instructs the browser to download
        the object rather than render it inline. Closes stored-XSS via a
        ``text/html`` (or ``image/svg+xml``) Content-Type that the
        uploader may have supplied at upload time. The original
        ``Content-Type`` is left intact for clients that explicitly want
        the bytes.
        """
        # The download is named ``download_name`` when given (the user's
        # original filename), else the key's basename; either way the
        # quoted name is reduced to safe ASCII, and the full name goes in
        # the RFC 5987 ``filename*`` form.
        import os as _os
        import re as _re
        from urllib.parse import quote as _quote
        name = _os.path.basename(download_name or filename) or "download"
        ascii_name = _re.sub(r'[^A-Za-z0-9._ -]', "_", name)[:200] or "download"
        disposition = f'attachment; filename="{ascii_name}"'
        if ascii_name != name:
            disposition += f"; filename*=UTF-8''{_quote(name[:200], safe='')}"
        url = self._presigner.generate_presigned_url(
            'get_object',
            Params={
                'Bucket': self.bucket_name,
                'Key': filename,
                'ResponseContentDisposition': disposition,
            },
            ExpiresIn=expires_in,
        )
        return url

    async def get_file_stream(self, filename: str, chunk_size: int = 64 * 1024):
        """Stream a file from MinIO as an async iterator of chunks, each read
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
