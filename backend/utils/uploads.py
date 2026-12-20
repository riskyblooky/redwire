"""Bounded reads for `UploadFile` request bodies.

Centralized so every upload-accepting route applies the same byte cap
and reuses the same 413 shape. The chunked reader never lets more than
``max_bytes`` accumulate in memory — the moment the running total
exceeds the cap, the function raises and the partial buffer is dropped.
"""
from __future__ import annotations

import logging
import mimetypes
import os
import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, UploadFile, status


logger = logging.getLogger(__name__)


# Shared caps for the attachment surfaces. Each is consumed by more than
# one router (evidence upload lives in findings.py, testcases.py AND
# engagements.py), so they live here rather than being redeclared per
# router — a per-router copy would drift the moment one is tuned.
#
# The frontend reads these from GET /upload-limits (routers/upload_limits.py)
# to raise an early toast; the server stays the authority.
MAX_EVIDENCE_BYTES = int(os.getenv("EVIDENCE_MAX_BYTES", str(100 * 1024 * 1024)))
MAX_INTEL_ATTACHMENT_BYTES = int(
    os.getenv("INTEL_ATTACHMENT_MAX_BYTES", str(50 * 1024 * 1024))
)
MAX_VAULT_FILE_BYTES = int(os.getenv("VAULT_FILE_MAX_BYTES", str(25 * 1024 * 1024)))
MAX_MARKDOWN_IMAGE_BYTES = int(os.getenv("MARKDOWN_IMAGE_MAX_BYTES", str(10 * 1024 * 1024)))

# Single-router caps, kept here with the rest so every upload size limit
# (and its env knob) is in one place.
# GHSA-4m4r-qhpf-5r8x: asset-import uploads (sized for an MSP-scale engagement).
MAX_ASSET_IMPORT_BYTES = int(os.getenv("ASSET_IMPORT_MAX_BYTES", str(25 * 1024 * 1024)))
# GHSA-h77m-pjqc-5cm3: profile photos.
MAX_PROFILE_PHOTO_BYTES = int(os.getenv("PROFILE_PHOTO_MAX_BYTES", str(5 * 1024 * 1024)))
# GHSA-q8q6-22jx-7rjj: aggregate evidence in JSON_ZIP / JSON_LAYOUT_ZIP report
# exports. A policy limit, not a memory one (the archive spools to disk).
REPORT_EXPORT_MAX_EVIDENCE_BYTES = int(
    os.getenv("REPORT_EXPORT_MAX_EVIDENCE_BYTES", str(50 * 1024 * 1024))
)
# Wordlists; matches nginx client_max_body_size (200M).
MAX_WORDLIST_BYTES = int(os.getenv("WORDLIST_MAX_BYTES", str(200 * 1024 * 1024)))
# GHSA-f826-6226-4rfw: engagement-import archives (the zip-bomb ratio cap
# stays with the importer in routers/engagements_transfer.py).
IMPORT_MAX_ARCHIVE_BYTES = int(
    os.getenv("ENGAGEMENT_IMPORT_MAX_ARCHIVE_BYTES", str(200 * 1024 * 1024))
)
# Word report templates (routers/report_docx_templates.py); the zip-bomb caps
# on the package's contents are in utils/reports/word/validate.py.
MAX_DOCX_TEMPLATE_BYTES = int(os.getenv("DOCX_TEMPLATE_MAX_BYTES", str(20 * 1024 * 1024)))

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# The image's mime database doesn't know .docx, so a saved Word report (and a
# .docx evidence upload) was stored as application/octet-stream.
mimetypes.add_type(DOCX_MIME, ".docx")
# Same for a saved findings spreadsheet.
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
mimetypes.add_type(XLSX_MIME, ".xlsx")


_SCANNER_IMPORT_DEFAULT_BYTES = 50 * 1024 * 1024


def scanner_import_max_bytes() -> int:
    """The cap on scanner-output imports (routers/imports.py) and spray logs
    (routers/spray.py): ``SCANNER_IMPORT_MAX_BYTES``, default 50 MiB; an
    empty or non-integer value keeps the default. Read per request (not at
    import like the constants above) so it can be tuned without a restart.
    GHSA-h77m-pjqc-5cm3 follow-up: paired with ``read_upload_capped`` so an
    oversized body is refused before it is held in memory."""
    raw = os.environ.get("SCANNER_IMPORT_MAX_BYTES", "").strip()
    try:
        return int(raw) if raw else _SCANNER_IMPORT_DEFAULT_BYTES
    except ValueError:
        return _SCANNER_IMPORT_DEFAULT_BYTES


def sanitize_original_filename(raw: Optional[str], fallback: str = "upload") -> str:
    """Normalize a user-supplied filename for safe storage in the DB
    ``original_filename`` column.

    GHSA-fwvp-qc8h-r5p4 follow-up. The GHSA fix sanitizes at every emit
    sink (JSON_ZIP export ZIP members + manifest attachment paths). This
    helper adds source-side scrubbing so the stored value can be trusted
    at rest and by any future emit path we haven't yet audited.

    Applied transforms:
      1. Strip directory components — a client that sends
         ``../../etc/passwd`` or ``C:\\Users\\x\\bad.exe`` reduces to
         the basename. Windows-style backslashes normalized first.
      2. NFKC Unicode normalization — collapses look-alike codepoints
         (e.g. fullwidth Latin) so the stored value matches what a
         reader will see rendered. Matches the username normalization
         from GHSA-2hrj-c2v3-8p2v.
      3. Drop control characters (categories Cc, Cf) so a filename
         can't smuggle a CR/LF/NUL into any downstream serializer.
      4. Fall back to ``fallback`` if the sanitized result is empty
         (all-control, all-slashes, missing extension only).

    Returns a plain str; never raises.
    """
    if not raw:
        return fallback
    # Windows path separators are legal characters on POSIX; normalize
    # BEFORE basename so both platforms strip the same way.
    normalized = raw.replace("\\", "/")
    basename = os.path.basename(normalized)
    if not basename:
        return fallback
    # NFKC folds fullwidth / compat forms into their canonical shape.
    basename = unicodedata.normalize("NFKC", basename)
    # Drop control chars (Cc = other/control, Cf = other/format including
    # zero-width joiner shenanigans). Keeps printable Unicode.
    cleaned = "".join(
        ch for ch in basename if unicodedata.category(ch) not in ("Cc", "Cf")
    ).strip()
    if not cleaned:
        return fallback
    # Cap at a reasonable filename length — some filesystems reject > 255.
    if len(cleaned) > 255:
        stem, dot, ext = cleaned.rpartition(".")
        if dot and len(ext) < 32:
            cleaned = stem[: 255 - len(ext) - 1] + "." + ext
        else:
            cleaned = cleaned[:255]
    return cleaned


# GHSA-h77m-pjqc-5cm3 follow-up: client-supplied ``Content-Type`` is the
# stored-XSS gadget the original advisory closed by forcing
# ``Content-Disposition: attachment`` on presigned URLs. That fix neutered
# the most common rendering paths, but image-shaped MIMEs (notably
# ``image/svg+xml``) still ride <img>/<embed>/<iframe> consumers that can
# bypass the disposition header. Two separate exposures remain even with
# the disposition fix in place:
#   1. The MIME the server stores is consumed by the frontend to decide
#      whether to inline-preview the file. An attacker-controlled MIME
#      lets them choose that branch.
#   2. SVG bytes can carry inline JS that fires when rendered as an image.
# This helper closes both: server picks the MIME from the *filename
# suffix* (never from the request header), and SVG is folded down to
# ``application/octet-stream`` so the frontend never picks the image
# branch for it. SVG is the only image type known to carry executable
# content, so the rest of the inline-preview UX (PNG / JPG / PDF
# screenshots) is preserved.
_UNSAFE_GUESSED_TYPES = frozenset({"image/svg+xml"})


def safe_content_type(filename: Optional[str]) -> str:
    """Derive a content type for storage and metadata that doesn't trust
    the client. ``filename`` is taken from ``UploadFile.filename``; the
    suffix is still client-supplied but it's a single discrete token, not
    an arbitrary header string, and the server has already sanitised the
    filename at the storage layer.

    Returns ``application/octet-stream`` for unknown extensions and for
    any extension that maps to a known XSS-carrying MIME (currently only
    ``image/svg+xml``).
    """
    if not filename:
        return "application/octet-stream"
    guessed, _ = mimetypes.guess_type(filename)
    if guessed is None or guessed in _UNSAFE_GUESSED_TYPES:
        return "application/octet-stream"
    return guessed


async def read_upload_capped(
    file: UploadFile,
    max_bytes: int,
    *,
    detail: Optional[str] = None,
    chunk_size: int = 64 * 1024,
) -> bytes:
    """Read ``file`` into memory, refusing with 413 if the upload exceeds
    ``max_bytes``.

    The reader pulls ``chunk_size`` at a time and bails as soon as the
    accumulated total crosses the cap, so a hostile multi-GB upload
    can't drive worker memory past the limit even briefly. Bytes
    already buffered are released when the exception unwinds the stack.
    """
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            logger.warning(
                "Refused upload of %s: size > %d bytes (read %d before tripping the cap)",
                file.filename or "<unknown>", max_bytes, total,
            )
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=detail or (
                    f"Upload exceeds the {max_bytes}-byte size limit."
                ),
            )
        chunks.append(chunk)
    return b"".join(chunks)


def content_disposition_attachment(filename: Optional[str]) -> str:
    """Build a safe ``Content-Disposition: attachment`` header value.

    Emits BOTH an ASCII-sanitised ``filename=`` fallback and an RFC 5987
    ``filename*=UTF-8''<percent-encoded>`` form (RFC 6266 dual-emission), so a
    non-ASCII name (e.g. an engagement title with accented characters) doesn't
    raise a latin-1 encode error when the header is serialised, and clients
    still render the real name. Also strips CR/LF to prevent header injection.
    """
    from urllib.parse import quote
    raw = (filename or "download").replace("\r", "").replace("\n", "")
    ascii_fallback = "".join(
        c if 32 <= ord(c) < 127 and c not in '"\\' else "_" for c in raw
    ) or "download"
    utf8_encoded = quote(raw, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{utf8_encoded}"


# ── Storing an upload ───────────────────────────────────────────────────────

_SAFE_EXT = re.compile(r"\.[A-Za-z0-9]{1,10}")


def storage_key(original_name: Optional[str], prefix: str = "") -> str:
    """``[prefix/]{uuid}{ext}``. The key never carries the uploader's
    filename (path separators, quotes, control characters); only an
    extension of 1-10 letters/digits survives, so downloads and the
    extension-derived content type still work."""
    ext = os.path.splitext(original_name or "")[1]
    ext = ext.lower() if _SAFE_EXT.fullmatch(ext) else ""
    name = f"{uuid.uuid4()}{ext}"
    return f"{prefix.strip('/')}/{name}" if prefix else name


@dataclass(frozen=True)
class StoredUpload:
    key: str                # object key (Evidence.filename / IntelAttachment.filename)
    original_filename: str  # sanitised display name
    content_type: str       # server-derived; stored on the row and the object
    size: int


async def store_upload(db, body: bytes, original_name: Optional[str], *, prefix: str = "",
                       fallback_name: str = "upload") -> StoredUpload:
    """Upload ``body`` under a fresh key tied to ``db``'s transaction (the
    object is removed if the transaction rolls back). The content type comes
    from the extension (``safe_content_type``), never the client's header.

    Surfaces with stricter rules keep their own: encrypted vault files,
    magic-byte-sniffed profile photos, allow-listed markdown images."""
    from utils import storage_tx
    key = storage_key(original_name, prefix)
    content_type = safe_content_type(original_name)
    await storage_tx.upload(db, body, key, content_type)
    return StoredUpload(key=key, original_filename=sanitize_original_filename(original_name, fallback=fallback_name),
                        content_type=content_type, size=len(body))
