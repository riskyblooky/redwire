"""One masking contract for secrets returned by the API.

Every settings surface (auth / SMTP settings, AI settings, plugin settings,
automation webhooks) follows it:

- A stored secret is returned as ``mask_secret(value)``: ``••••••••`` when
  set, ``""`` when not. No characters of the secret are shown.
- A submitted value containing ``MASK`` is the form echoing the mask back:
  it means "keep the stored value" and is never saved
  (``submitted_secret`` returns None for it).
- Certificates aren't secrets; ``mask_certificate`` keeps the ends of the
  PEM so an admin can tell which one is set (the same sentinel applies).
"""

from __future__ import annotations

from typing import Any, Optional

MASK = "••••"
MASKED_SECRET = "••••••••"


def is_masked(value: Any) -> bool:
    return isinstance(value, str) and MASK in value


def mask_secret(value: Optional[str]) -> str:
    return MASKED_SECRET if value else ""


def mask_certificate(value: Optional[str]) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return MASKED_SECRET
    return value[:4] + MASK + value[-4:]


def submitted_secret(value: Optional[str]) -> Optional[str]:
    """The value to store for a submitted secret, or None to keep the
    stored one (not sent, or the mask echoed back). ``""`` clears it."""
    if value is None or is_masked(value):
        return None
    return value
