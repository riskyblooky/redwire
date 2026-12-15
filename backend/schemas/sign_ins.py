"""Response models for the caller's own sign-in history (/auth/me/sign-ins)."""

from __future__ import annotations

from typing import Optional

from schemas.base import ResponseModel, Timestamp
from schemas.page import Page


class MySignIn(ResponseModel):
    """One sign-in attempt on the caller's account: a password / SSO login
    (``event_type`` "login") or a failed 2FA step ("mfa_challenge")."""
    id: str
    created_at: Optional[Timestamp] = None
    event_type: str
    outcome: str  # success | failure
    ip: Optional[str] = None
    user_agent: Optional[str] = None
    provider: Optional[str] = None  # local | ldap | saml (recorded on success)
    mfa: Optional[str] = None  # totp | recovery_code, when a second factor was used
    reason: Optional[str] = None  # why a failure failed


MySignInPage = Page[MySignIn]
