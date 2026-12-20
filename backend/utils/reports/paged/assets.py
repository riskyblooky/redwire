"""Images for a paged render: staged by the parent, checked by the child.

``stage`` runs in the web worker: it downloads each evidence image,
markdown image and the theme logo from the object store into the job's
private directory as raw bytes, without decoding anything. ``check_images``
runs in the render process: every file is opened with Pillow under a pixel
cap and must be PNG, JPEG, GIF or WebP by content (BMP is converted to PNG);
a file that fails is left out and reported, never passed on. Only captures
wider than 3200 px are reduced (to 2400 px): shrinking ordinary screenshots
was measured to save no memory, take longer and make the PDF larger.
"""
from __future__ import annotations

import base64
import logging
import os
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

MAX_PIXELS = 40_000_000      # refuse decompression bombs before decoding
SHRINK_OVER_PX = 3200        # only very wide captures are reduced ...
PRINT_PX = 2400              # ... to this width
# All staged files of one job together (each file is also held to the
# evidence upload limit).
MAX_JOB_ASSET_BYTES = 256 * 1024 * 1024

_FORMAT_EXT = {'PNG': '.png', 'JPEG': '.jpg', 'GIF': '.gif', 'WEBP': '.webp'}


# ── parent: staging ─────────────────────────────────────────────────────────

def _write_private(path: str, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as fh:
        fh.write(data)


def stage(storage, items: Iterable[tuple[str, str]], directory: str,
          max_file_bytes: Optional[int] = None) -> tuple[dict, list]:
    """Download ``(key, storage_key)`` pairs into ``directory``.

    Returns ``({key: file path}, [keys not staged])``. Nothing is decoded
    here. A file over the per-file limit, or past the job's total, is left
    out (the template then prints the caption without the image)."""
    if max_file_bytes is None:
        from utils.uploads import MAX_EVIDENCE_BYTES
        max_file_bytes = MAX_EVIDENCE_BYTES
    staged: dict = {}
    missing: list = []
    total = 0
    for key, storage_key in items:
        if not storage_key or storage is None:
            missing.append(key)
            continue
        import io
        buf = io.BytesIO()
        try:
            storage.s3.download_fileobj(storage.bucket_name, storage_key, buf)
        except Exception as exc:
            logger.warning('paged report: could not fetch image %r: %s', storage_key, exc)
            missing.append(key)
            continue
        data = buf.getvalue()
        if len(data) > max_file_bytes or total + len(data) > MAX_JOB_ASSET_BYTES:
            logger.warning('paged report: %r left out (%d bytes; file or job limit)', storage_key, len(data))
            missing.append(key)
            continue
        total += len(data)
        path = os.path.join(directory, f'{key}.raw')
        _write_private(path, data)
        staged[key] = path
    return staged, missing


def stage_logo(logo_base64: Optional[str], directory: str) -> Optional[str]:
    """The theme logo (a base64 data URI or bare base64) written to the job
    directory when its bytes start like a known raster type; else None."""
    if not logo_base64:
        return None
    try:
        raw = logo_base64.split(',', 1)[1] if ',' in logo_base64 else logo_base64
        data = base64.b64decode(raw, validate=False)
    except (ValueError, TypeError):
        logger.warning('paged report: theme logo is not valid base64; left out')
        return None
    if not data.startswith((b'\x89PNG', b'\xff\xd8', b'GIF8', b'RIFF')):
        return None
    if len(data) > 10 * 1024 * 1024:
        return None
    path = os.path.join(directory, 'logo.raw')
    _write_private(path, data)
    return path


# ── child: checks ───────────────────────────────────────────────────────────

def check_images(staged: dict, directory: str) -> tuple[dict, dict]:
    """Open every staged file under the pixel cap. Returns
    ``({key: checked file path with a real extension}, {key: reason})``."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    ok: dict = {}
    dropped: dict = {}
    for key, path in staged.items():
        try:
            with Image.open(path) as im:
                fmt = im.format
                if im.width * im.height > MAX_PIXELS:
                    raise ValueError('too many pixels')
                if fmt == 'BMP':
                    out = os.path.join(directory, f'{key}.png')
                    im.convert('RGBA' if 'A' in im.mode else 'RGB').save(out, 'PNG')
                    ok[key] = out
                    continue
                if fmt not in _FORMAT_EXT:
                    raise ValueError(f'format {fmt} not allowed')
                if im.width > SHRINK_OVER_PX:
                    small = im.resize((PRINT_PX, max(1, round(im.height * PRINT_PX / im.width))),
                                      Image.LANCZOS)
                    out = os.path.join(directory, f'{key}{_FORMAT_EXT[fmt]}')
                    if fmt == 'JPEG':
                        small.convert('RGB').save(out, 'JPEG', quality=88)
                    else:
                        out = os.path.join(directory, f'{key}.png')
                        small.save(out, 'PNG')
                    ok[key] = out
                    continue
                im.verify()
            out = os.path.join(directory, f'{key}{_FORMAT_EXT[fmt]}')
            os.replace(path, out)
            ok[key] = out
        except Exception as exc:  # Pillow raises many types on bad input
            dropped[key] = f'{exc.__class__.__name__}: {str(exc)[:120]}'
    return ok, dropped
