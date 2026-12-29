"""Per-account budget for password / 2FA step-up checks.

The routes that ask for your current password (and 2FA code) before a
sensitive change — password, email, minting an API token — are a password
oracle and then a 2FA oracle for whoever holds a stolen session. The
per-IP rate limit on each route doesn't hold against an attacker spreading
requests over many addresses, so the attempts are also counted per account,
in Redis (shared by every worker): past ``STEPUP_MAX_ATTEMPTS`` in
``STEPUP_WINDOW_S`` the account's step-ups are refused until the window ends.

Only attempts are counted, not just failures: these changes are rare, so a
legitimate user never comes near the budget, and counting before the check
means a failure can't be hidden by an error path. While Redis is down the
budget isn't enforced (the per-IP limit still is).
"""
import asyncio
import logging
import os
import time

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

STEPUP_MAX_ATTEMPTS = int(os.getenv("STEPUP_MAX_ATTEMPTS", "10"))
STEPUP_WINDOW_S = int(os.getenv("STEPUP_WINDOW_S", "900"))

_client = None
_client_loop = None
_failed_at = 0.0


async def _redis():
    global _client, _client_loop, _failed_at
    loop = asyncio.get_running_loop()
    if _client is not None and _client_loop is loop:
        return _client
    if time.monotonic() - _failed_at < 10:
        return None
    try:
        import config
        if not config.redis_configured():
            return None
        import redis.asyncio as aioredis
        c = aioredis.from_url(config.redis_url(), socket_connect_timeout=2, socket_timeout=5)
        await c.ping()
    except Exception:
        _failed_at = time.monotonic()
        logger.warning("step-up throttle: Redis unreachable; per-account budget not enforced", exc_info=True)
        return None
    _client, _client_loop = c, loop
    return c


async def count_stepup_attempt(user, request=None) -> None:
    """Count one step-up attempt for ``user``; 429 once the budget is spent."""
    r = await _redis()
    if r is None:
        return
    key = f"rw:stepup:{user.id}"
    try:
        attempts = await r.incr(key)
        if attempts == 1:
            await r.expire(key, STEPUP_WINDOW_S)
    except Exception:
        logger.warning("step-up throttle: Redis error; per-account budget not enforced", exc_info=True)
        return
    if attempts > STEPUP_MAX_ATTEMPTS:
        if attempts == STEPUP_MAX_ATTEMPTS + 1:
            from utils.security_events import record_security_event
            await record_security_event("stepup_throttled", request=request, user=user, outcome="failure",
                                        details={"window_s": STEPUP_WINDOW_S})
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many password checks for this account. Try again in a few minutes.",
        )
