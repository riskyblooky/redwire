from pydantic import BaseModel, EmailStr, Field, computed_field, field_validator, ConfigDict
from schemas._field_limits import (
    EMAIL,
    HEX_COLOR,
    NAME,
    PASSWORD,
    PROFILE_PHOTO,
    REGISTRATION_CODE,
    SHORT_ENUM_STR,
    THEME_KEY,
    TOKEN,
    TOTP_CODE,
    USERNAME,
    UUID_FIELD,
)
from typing import Optional, List
import re
import unicodedata
from models.user import UserRole
from schemas.rbac import GroupResponse
from schemas.base import Instant, ResponseModel

# Username allowlist: 2-50 chars from [a-z0-9._-], must start AND end with
# an alphanumeric. Applied AFTER NFKC + casefold so fullwidth/Cyrillic/etc.
# collapse to their canonical form (or fail) before the regex runs.
# GHSA-2hrj-c2v3-8p2v.
_USERNAME_ALLOWED = re.compile(r"^[a-z0-9][a-z0-9._-]{0,48}[a-z0-9]$")


# GHSA-fp33-983q-99r9 #4 (CWE-1240): bcrypt truncates inputs at 72 bytes
# and silently ignores anything beyond that. A user setting a password
# longer than 72 bytes actually only had the first 72 bytes protecting
# their account — anyone typing a different string with the same first
# 72 bytes could log in. Cap at the source (schema layer) rather than
# rely on the caller to enforce.
#
# The cap is on the UTF-8-encoded byte length, not the character count,
# because bcrypt operates on bytes. A 60-character emoji password would
# be well over 72 bytes and get truncated even though its len() reads
# below the cap.
def _validate_password_bcrypt_safe(v: str) -> str:
    encoded_len = len(v.encode("utf-8"))
    if encoded_len > 72:
        raise ValueError(
            f"Password exceeds bcrypt's 72-byte limit ({encoded_len} bytes). "
            "Choose a shorter password or one with fewer multi-byte characters."
        )
    return v


def canonicalize_username(v: str) -> str:
    """NFKC-normalize + casefold — the raw canonicalisation step.

    Registration adds a strict ASCII allowlist on top (see
    ``normalize_username`` below); login uses this raw form so it
    matches whatever is stored regardless of what the user types.
    Do NOT use this on user-chosen names at registration time — the
    allowlist check is what closes the homograph spoof."""
    return unicodedata.normalize("NFKC", v).casefold()


def normalize_username(v: str) -> str:
    """NFKC-normalize + casefold + strict ASCII allowlist.

    Closes the Unicode homograph spoof on registration (GHSA-2hrj-c2v3-8p2v).
    Order matters: NFKC first collapses fullwidth / compatibility forms into
    their canonical letters (so 'ａｄｍｉｎ' becomes 'admin' and gets caught by
    case-fold dedup against an existing 'admin'); casefold then handles
    cases the .lower() method misses (eszett, etc.). Anything not in the
    ASCII allowlist after that — Cyrillic 'а' (U+0430), control chars,
    invisibles, etc. — falls out at the regex.
    """
    v = canonicalize_username(v)
    if not _USERNAME_ALLOWED.fullmatch(v):
        raise ValueError(
            "Username must be 2-50 ASCII chars from [a-z0-9._-] and must "
            "start and end with an alphanumeric (case-insensitive)."
        )
    return v


class UserBase(BaseModel):
    username: str = Field(..., min_length=2, max_length=USERNAME)
    email: EmailStr = Field(..., max_length=EMAIL)  # RFC 5321
    full_name: Optional[str] = Field(None, max_length=NAME)
    profile_photo: Optional[str] = Field(None, max_length=PROFILE_PHOTO)

    @field_validator("username")
    @classmethod
    def _validate_username(cls, v: str) -> str:
        return normalize_username(v)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, v: str) -> str:
        # GHSA-7x2f-ff7r-h388 #11 (CWE-178): canonicalise so the
        # uniqueness check at /auth/register can't be bypassed by
        # varying case. Both self-register (UserCreate → UserBase)
        # and admin-create (routers/admin.py::AdminUserCreate) apply
        # the same `.strip().lower()`.
        return v.strip().lower()

class UserCreate(UserBase):
    # max_length caps unauth body allocation before the route runs (GHSA-8r3m-6x57-pg97).
    # bcrypt truncates at 72 bytes, but 256 leaves headroom for future hashes (argon2 etc.).
    # The _validate_password_bcrypt_safe validator enforces the ACTUAL bcrypt-safe
    # byte cap of 72 (GHSA-fp33-983q-99r9 #4) — max_length is the alloc guard only.
    password: str = Field(..., min_length=8, max_length=PASSWORD)
    registration_code: Optional[str] = Field(default=None, max_length=REGISTRATION_CODE)

    _v_password_bcrypt = field_validator("password")(_validate_password_bcrypt_safe)

ALLOWED_THEMES = {"purple", "crimson", "blue", "emerald", "amber", "custom"}
ALLOWED_PALETTES = {"aurora", "operator", "half-dark", "light"}


class UserUpdate(BaseModel):
    email: Optional[EmailStr] = Field(None, max_length=EMAIL)
    full_name: Optional[str] = Field(None, max_length=NAME)
    profile_photo: Optional[str] = Field(None, max_length=PROFILE_PHOTO)
    role: Optional[UserRole] = None
    is_active: Optional[bool] = None
    group_ids: Optional[List[str]] = None
    theme_preference: Optional[str] = Field(None, max_length=THEME_KEY)
    theme_palette: Optional[str] = Field(None, max_length=THEME_KEY)
    theme_accent_custom: Optional[str] = Field(None, max_length=HEX_COLOR)
    # Required when changing `email` on the self-update endpoint
    # (GHSA-hc9w-hggj-r52w): email is the password-reset identity,
    # so a credential-class proof-of-possession is required.
    current_password: Optional[str] = Field(None, max_length=PASSWORD)
    totp_code: Optional[str] = Field(None, min_length=6, max_length=TOTP_CODE)

class UserPasswordUpdate(BaseModel):
    # max_length caps the per-request allocation. GHSA-8r3m-6x57-pg97 follow-up.
    old_password: str = Field(..., max_length=PASSWORD)
    new_password: str = Field(..., min_length=8, max_length=PASSWORD)
    totp_code: Optional[str] = Field(None, min_length=6, max_length=TOTP_CODE)

    # GHSA-fp33-983q-99r9 #4: new_password gets the bcrypt-safe byte-length
    # check. old_password intentionally does NOT — legacy passwords set
    # before this validator landed may exceed 72 bytes; rejecting them at
    # verify time would lock the operator out of the password-change flow.
    _v_new_password_bcrypt = field_validator("new_password")(_validate_password_bcrypt_safe)

class UserResponse(BaseModel):
    id: str
    username: str
    email: str  # plain str — external providers (LDAP/SAML) may use non-standard TLDs
    full_name: Optional[str] = None
    profile_photo: Optional[str] = None
    role: UserRole
    is_active: bool
    totp_enabled: bool = False
    # Number of 2FA recovery codes still available for self-service
    # account recovery. The settings UI surfaces this so the user
    # knows when to regenerate. GHSA-vm6w-9wm5-q367 follow-up.
    recovery_codes_remaining: int = 0
    auth_provider: str = "local"
    must_change_password: bool = False
    created_at: Instant
    last_login: Optional[Instant] = None
    last_active: Optional[Instant] = None
    groups: List[GroupResponse] = []
    theme_preference: str = "purple"
    theme_palette: str = "aurora"
    theme_accent_custom: Optional[str] = None

    # What the role grants without a group or an engagement assignment,
    # from the same helpers the API enforces, so the UI never restates
    # role names to decide what to show.
    @computed_field
    @property
    def holds_every_global_permission(self) -> bool:
        from auth.permissions import holds_every_global_permission
        return holds_every_global_permission(self)

    @computed_field
    @property
    def reads_admin_settings(self) -> bool:
        from auth.dependencies import reads_admin_settings
        return reads_admin_settings(self)

    @computed_field
    @property
    def sees_every_engagement(self) -> bool:
        from auth.rbac import sees_every_engagement
        return sees_every_engagement(self)

    @computed_field
    @property
    def writes_every_engagement(self) -> bool:
        from auth.rbac import writes_every_engagement
        return writes_every_engagement(self)

    model_config = ConfigDict(from_attributes=True)

class AdminUserResponse(UserResponse):
    """A row of the admin users list. ``can_manage``: the caller may edit,
    reset or delete this account (manage_users plus the user-manager
    ceiling, auth.permissions.guard_user_admin_action)."""
    can_manage: bool = False


class UserSummary(BaseModel):
    id: str
    username: str
    email: Optional[str] = None
    full_name: Optional[str] = None
    profile_photo: Optional[str] = None
    role: UserRole

    model_config = ConfigDict(from_attributes=True)

class UserLogin(BaseModel):
    # max_length caps unauth body allocation before the route runs (GHSA-8r3m-6x57-pg97).
    username: str = Field(..., max_length=USERNAME)
    password: str = Field(..., max_length=PASSWORD)
    totp_code: Optional[str] = Field(default=None, min_length=6, max_length=TOTP_CODE)

    @field_validator("username")
    @classmethod
    def _canonicalize_username(cls, v: str) -> str:
        # Registration casefolds via ``normalize_username`` (Unicode-
        # homograph defense, GHSA-2hrj-c2v3-8p2v), so the row lands in
        # the DB lowercased. Without matching canonicalisation here,
        # a user who chose "JDoe" at signup can't log back in with
        # "JDoe" (or any case other than the exact casefolded form)
        # because the SQL lookup on /auth/login is byte-exact.
        #
        # Only canonicalize — no ASCII-allowlist validation. A junk
        # username won't match any row; letting the request through
        # to the standard "invalid credentials" response is what
        # keeps the login surface free of user-enumeration leaks. A
        # loud validation error here would say "this shape can't
        # exist" for values that were once accepted by an older
        # registration path or by an admin-side create.
        return canonicalize_username(v)

class LoginResponse(ResponseModel):
    """/auth/login, /auth/verify-2fa, /auth/force-change-password. The
    refresh token travels as an HttpOnly cookie; ``refresh_token`` is
    always "". With ``requires_2fa`` the access token is a 5-minute
    2FA-pending token for /auth/verify-2fa."""
    access_token: str
    refresh_token: str = ""
    token_type: str = "bearer"
    requires_2fa: bool = False
    must_change_password: Optional[bool] = None
    message: Optional[str] = None


class AccessTokenResponse(ResponseModel):
    access_token: str


class TokenResponse(ResponseModel):
    """/auth/refresh: a new access token. The refresh token stays in its
    HttpOnly cookie, so ``refresh_token`` is always ""."""
    access_token: str
    refresh_token: str = ""
    token_type: str = "bearer"


class SplashConfig(ResponseModel):
    enabled: bool
    title: str
    message: str


class TokenRefresh(BaseModel):
    # /auth/refresh has no @limiter decorator and the value is fed through
    # decode_token -> jwt.decode -- O(n) over attacker-controlled data.
    # max_length caps the per-request allocation. GHSA-8r3m-6x57-pg97.
    refresh_token: str = Field(..., max_length=TOKEN)

class TotpSetupResponse(BaseModel):
    secret: str
    qr_code: str
    otpauth_uri: str

class TotpSetupRequest(BaseModel):
    # max_length caps body allocation before the route runs. GHSA-8r3m-6x57-pg97 follow-up.
    password: str = Field(..., max_length=PASSWORD)

class TotpVerifyRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=TOTP_CODE)


class TwoFactorVerifyRequest(BaseModel):
    """Login-time 2FA submission. Accepts either a 6-digit TOTP code OR
    an 8-char alnum recovery code (``XXXX-XXXX``); dispatcher in the
    verify-2fa handler routes based on shape. GHSA-vm6w-9wm5-q367
    follow-up — replaces the digits-only ``TotpVerifyRequest`` at
    that endpoint.
    """
    # 6-char minimum covers TOTP; 24 is generous headroom for
    # whitespace/hyphens around an 8-char recovery code.
    code: str = Field(..., min_length=6, max_length=24)


class TotpVerifySetupResponse(BaseModel):
    """Response shape for ``POST /auth/totp/verify-setup``.

    ``recovery_codes`` is the *only* time the plaintext codes are sent.
    After this response, only bcrypt hashes are stored. GHSA-vm6w-9wm5-q367.
    """
    message: str
    recovery_codes: List[str] = []
    # Every session is revoked when 2FA is enabled, the caller's included;
    # this is the caller's fresh one (refresh token rides the cookie).
    access_token: Optional[str] = None


class RecoveryCodesRegenerateRequest(BaseModel):
    """Body for ``POST /auth/totp/recovery-codes/regenerate``.
    Requires both the password and a valid TOTP code — re-issuing
    recovery codes is a credential-class event, same shape as
    ``/totp/disable``.
    """
    password: str = Field(..., max_length=PASSWORD)
    code: str = Field(..., min_length=6, max_length=TOTP_CODE)


class RecoveryCodesResponse(BaseModel):
    """Response shape for the regenerate endpoint. Same one-shot
    plaintext-then-hash discipline as the verify-setup response."""
    recovery_codes: List[str] = []


class TotpDisableRequest(BaseModel):
    # max_length caps body allocation before the route runs (GHSA-8r3m-6x57-pg97).
    password: str = Field(..., max_length=PASSWORD)
    code: str = Field(..., min_length=6, max_length=TOTP_CODE)



class ForceChangePasswordRequest(BaseModel):
    # max_length caps body allocation before the route runs. GHSA-8r3m-6x57-pg97 follow-up.
    current_password: str = Field(..., max_length=PASSWORD)
    new_password: str = Field(..., min_length=8, max_length=PASSWORD)
    _v_new_password_bcrypt = field_validator("new_password")(_validate_password_bcrypt_safe)



class HeartbeatBody(BaseModel):
    """Optional resource context — set by the frontend to the record currently
    open (finding/testcase/asset/note). Enables per-resource time-on-task."""
    resource_type: Optional[str] = Field(None, max_length=SHORT_ENUM_STR)
    resource_id: Optional[str] = Field(None, max_length=UUID_FIELD)
