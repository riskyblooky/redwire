"""Security notices by email: the account's owner hears about every change to
its password or two-factor authentication, whatever their notification
settings are (a stolen session could mute those first). Nothing is sent
while email is off."""

from __future__ import annotations

import logging
from typing import Optional

from database import AsyncSessionLocal

logger = logging.getLogger(__name__)


def queue_security_notice(db, user, event: str) -> None:
    """Send the notice once ``db`` commits; call it before the commit that
    saves the change. ``event``: a key of ``email_templates.SECURITY_EVENTS``."""
    from utils.collaboration import _after_commit_do
    to_email, username, name = user.email, user.username, user.full_name
    if to_email:
        _after_commit_do(db, lambda: deliver(to_email, event, username, name))


async def deliver(to_email: str, event: str, username: str, name: Optional[str]) -> None:
    """Own session: the request's is closing by now. Never raises."""
    from utils.email_service import send_security_notice
    try:
        async with AsyncSessionLocal() as db:
            await send_security_notice(db, to_email, event, username, name)
    except Exception as e:
        logger.error("Failed to send security notice %s to %s: %s", event, to_email, e)
