"""Admin settings and user administration: users, stats scope mode, peer review and scoring policy, deleted-engagement logs."""

from __future__ import annotations

from auth.rbac import _STATS_SCOPE_MODE_VALID
from models.user import UserRole
from schemas.base import Instant, ResponseModel
from pydantic import BaseModel, EmailStr, Field, field_validator
from schemas._field_limits import EMAIL, ID_LIST, NAME, PASSWORD, SCORE_MODEL, SCORE_MODEL_LIST, USERNAME, UUID_FIELD, IdStr
from schemas.user import _validate_password_bcrypt_safe, normalize_username
from typing import Annotated, List, Literal, Optional, Optional as _Opt


class AdminUserCreate(BaseModel):
    username: str = Field(..., min_length=2, max_length=USERNAME)
    # GHSA-7x2f-ff7r-h388 #11 (CWE-178): admin-create previously used
    # `str` (raw text) for the email field while self-register uses
    # `EmailStr` — the two paths validated to different rules, so an
    # admin could create "Foo@BAR.com" while a subsequent self-register
    # of "foo@bar.com" would slip through the case-sensitive equality
    # check in the uniqueness query and create a shadow account.
    # Switched to EmailStr for shape parity and force-lowercase for
    # canonicalisation across both paths.
    email: EmailStr = Field(..., max_length=EMAIL)
    password: str = Field(..., min_length=8, max_length=PASSWORD)
    full_name: Optional[str] = Field("", max_length=NAME)
    # Same 72-byte bcrypt guard as self-registration (schemas/user.py).
    _v_password_bcrypt = field_validator("password")(_validate_password_bcrypt_safe)
    role: UserRole = UserRole.OPERATOR

    @field_validator("username")
    @classmethod
    def _validate_username(cls, v: str) -> str:
        # Shared with UserBase so admin-created and self-registered users
        # go through the same NFKC + casefold + ASCII allowlist.
        # GHSA-2hrj-c2v3-8p2v.
        return normalize_username(v)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, v: str) -> str:
        # GHSA-7x2f-ff7r-h388 #11: canonicalise so uniqueness checks
        # match self-register's post-normalize form.
        return v.strip().lower()


class StatsScopeModeResponse(BaseModel):
    mode: str


class StatsScopeModeUpdate(BaseModel):
    mode: str = Field(..., max_length=16)

    @field_validator("mode")
    @classmethod
    def _validate_mode(cls, v: str) -> str:
        v = (v or "").strip().lower()
        if v not in _STATS_SCOPE_MODE_VALID:
            raise ValueError(f"mode must be one of {sorted(_STATS_SCOPE_MODE_VALID)}")
        return v


class PeerReviewConfigResponse(BaseModel):
    required: bool
    min_approvals: int


class PeerReviewConfigUpdate(BaseModel):
    required: bool
    min_approvals: int = Field(2, ge=1, le=20)


class ScoringPolicyModelInfo(BaseModel):
    id: str
    label: str


class ScoringPolicyResponse(BaseModel):
    enabled_models: Optional[List[str]] = None   # null ⇒ all available enabled
    default_model: Optional[str] = None
    locked_model: Optional[str] = None            # forces this one model everywhere
    available_models: List[ScoringPolicyModelInfo]


class ScoringPolicyUpdate(BaseModel):
    # Model ids match findings.score_model (String(64)).
    enabled_models: Optional[List[Annotated[str, Field(max_length=SCORE_MODEL)]]] = Field(None, max_length=SCORE_MODEL_LIST)
    default_model: Optional[str] = Field(None, max_length=SCORE_MODEL)
    locked_model: Optional[str] = Field(None, max_length=SCORE_MODEL)


class ReportEngineSetting(BaseModel):
    """The site's default PDF engine while both exist
    (docs/report-engine-weasyprint.md 10.1)."""
    pdf_engine: Literal["reportlab", "weasyprint"] = "weasyprint"
    # PDF_ENGINE_FORCE: the operator's override, when set (read-only here).
    forced: Optional[Literal["reportlab", "weasyprint"]] = None


class ReportEngineSettingUpdate(BaseModel):
    pdf_engine: Literal["reportlab", "weasyprint"]


class DeletedEngagementLogGroupResponse(BaseModel):
    engagement_id: str
    engagement_name: _Opt[str] = None
    deleted_at: _Opt[Instant] = None
    deleted_by: _Opt[str] = None
    log_count: int
    first_at: _Opt[Instant] = None
    last_at: _Opt[Instant] = None
    # Who, by name (filled in by utils.user_refs for any route returning this).
    deleted_by_username: Optional[str] = None
    deleted_by_full_name: Optional[str] = None
    deleted_by_profile_photo: Optional[str] = None


class DeletedEngagementLogEntryResponse(BaseModel):
    id: str
    created_at: Instant
    username: _Opt[str] = None
    action: str
    resource_type: str
    resource_id: str
    resource_name: _Opt[str] = None
    details: _Opt[str] = None


# ── Bulk actions on the Operators table ──

AdminUserBulkActionName = Literal["add_group", "remove_group", "disable", "enable", "revoke_sessions"]


class AdminUserBulkAction(BaseModel):
    """One action applied to many accounts. ``group_id`` is required for
    add_group / remove_group. revoke_sessions needs manage_security_center
    (as the single sign-out does); the others need manage_users."""
    action: AdminUserBulkActionName
    user_ids: List[IdStr] = Field(..., min_length=1, max_length=ID_LIST)
    group_id: Optional[str] = Field(None, max_length=UUID_FIELD)


class AdminUserBulkSkip(ResponseModel):
    user_id: str
    username: Optional[str] = None
    reason: str


class AdminUserBulkResult(ResponseModel):
    action: AdminUserBulkActionName
    # Accounts the action changed.
    updated: List[str]
    # Accounts left as they were, and why (your own account, the last
    # admin, outside your user-manager ceiling, already in that state).
    skipped: List[AdminUserBulkSkip]


class AdminUserSummary(ResponseModel):
    """Counts for the Operators tab cards (the list itself is paged)."""
    total: int
    online: int
    admins: int
