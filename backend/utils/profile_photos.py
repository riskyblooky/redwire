"""Profile photos live in the object store under ``profile_photos/``.

``User.profile_photo`` keeps its pre-1.9.10 form, ``uploads/profile_photos/
<uuid>.<ext>``: it doubles as the URL the frontend fetches (``/uploads/...``),
so neither the API nor the UI changed when the files left the local disk.
"""

from __future__ import annotations

import re
from typing import Optional

MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

# Only the names the upload route generates: one or two UUIDs (older photos
# were <user-uuid>_<file-uuid>) and an image extension. Anything else,
# including traversal, is not a photo.
_KEY = re.compile(r"profile_photos/[0-9a-f-]{36}(?:_[0-9a-f-]{36})?\.(?:png|jpe?g|gif|webp)")


def photo_key(value: Optional[str]) -> Optional[str]:
    """The object key for a stored ``profile_photo`` value or ``/uploads/``
    path (``uploads/profile_photos/x.png`` → ``profile_photos/x.png``), or
    None when it isn't a profile photo."""
    if not value:
        return None
    v = value.lstrip("/")
    if v.startswith("uploads/"):
        v = v[len("uploads/"):]
    return v if _KEY.fullmatch(v) else None


def photo_value(key: str) -> str:
    """The ``profile_photo`` column value (and URL path) for ``key``."""
    return f"uploads/{key}"
