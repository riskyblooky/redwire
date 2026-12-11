"""Pydantic schemas for API token endpoints."""
from pydantic import BaseModel, Field, ConfigDict
from schemas._field_limits import PASSWORD, SHORT_NAME, TOTP_CODE
from schemas.base import Instant
from typing import Optional
from schemas.user_ref import UserRef


class ApiTokenCreate(BaseModel):
    """Request body for creating an API token.

    Minting a long-lived API token is a credential-issuance event, so the
    caller must prove possession of the account password (and TOTP if
    enabled). SSO/LDAP users don't have a local password to verify against
    and currently skip this check; see GHSA-7rcx-8hqc-mm5f.
    """
    name: str = Field(..., min_length=1, max_length=SHORT_NAME)
    permission: str = Field("ro", pattern="^(ro|rw)$")
    expires_at: Optional[Instant] = None
    password: Optional[str] = Field(None, max_length=PASSWORD)
    totp_code: Optional[str] = Field(None, min_length=6, max_length=TOTP_CODE)


class ApiTokenAdminCreate(ApiTokenCreate):
    """Admin variant — can specify target user."""
    user_id: str


class ApiTokenResponse(BaseModel):
    """Token metadata (never includes the raw token)."""
    id: str
    name: str
    token_prefix: str
    permission: str
    user_id: str
    created_at: Instant
    last_used_at: Optional[Instant] = None
    expires_at: Optional[Instant] = None
    is_active: bool
    created_by: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class ApiTokenCreatedResponse(ApiTokenResponse):
    """Response after token creation — includes the raw token (shown once)."""
    raw_token: str


class ApiTokenAdminResponse(ApiTokenResponse, UserRef("owner")):
    """Admin listing: ``owner`` is the user the token acts as (= user_id)."""
