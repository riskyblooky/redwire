"""The public URL of the web UI, used in e-mailed links and SSO redirects.

FRONTEND_URL wins; without it, the same fallback the prod compose file
uses (https://$DOMAIN_NAME, else https://localhost). Read in one place so
password-reset mails, notification mails and SSO redirects can't point at
three different defaults."""

from __future__ import annotations

import os
from typing import Optional


def frontend_url() -> str:
    url = (os.getenv("FRONTEND_URL") or "").strip()
    if not url:
        url = f"https://{(os.getenv('DOMAIN_NAME') or '').strip() or 'localhost'}"
    return url.rstrip("/")


def absolute_url(link: Optional[str]) -> Optional[str]:
    """A path in the app as a full URL; a full URL as it is."""
    return f"{frontend_url()}{link}" if link and link.startswith("/") else link
