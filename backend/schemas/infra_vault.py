from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List
from datetime import datetime
from schemas._field_limits import (
    DESCRIPTION,
    LONG_TEXT,
    NAME,
    SHORT_LABEL,
)
from schemas.base import Instant, ResponseModel
from schemas.user_ref import UserRef


class InfraVaultItemCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=NAME)
    item_type: str = Field(..., max_length=SHORT_LABEL)  # CREDENTIAL, KEY, FILE, NOTE
    username: Optional[str] = Field(None, max_length=NAME)
    password: Optional[str] = Field(None, max_length=4096)
    note: Optional[str] = Field(None, max_length=LONG_TEXT)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)


class InfraVaultItemUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    item_type: Optional[str] = Field(None, max_length=SHORT_LABEL)
    username: Optional[str] = Field(None, max_length=NAME)
    password: Optional[str] = Field(None, max_length=4096)
    note: Optional[str] = Field(None, max_length=LONG_TEXT)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)


class InfraVaultItemResponse(UserRef("created_by")):
    """List / write response — never carries the secret fields; only
    ``GET .../vault/{id}/reveal`` does (audited), as on the engagement vault."""
    id: str
    infra_item_id: str
    name: str
    item_type: str
    username: Optional[str] = None
    has_password: bool = False
    has_note: bool = False
    filename: Optional[str] = None
    description: Optional[str] = None
    updated_by: Optional[str] = None
    created_at: Instant
    updated_at: Instant

    # Who, by name (filled in by utils.user_refs for any route returning this).
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class InfraVaultItemRevealResponse(InfraVaultItemResponse):
    password: Optional[str] = None
    note: Optional[str] = None


class InfraVaultAccessResponse(BaseModel):
    user_id: str
    username: str
    display_name: Optional[str] = None
    profile_photo: Optional[str] = None
    granted_by: Optional[str] = None
    granted_at: Instant
    can_manage: bool = False

    # Who, by name (filled in by utils.user_refs for any route returning this).
    granted_by_username: Optional[str] = None
    granted_by_full_name: Optional[str] = None
    granted_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class InfraVaultAccessGrant(BaseModel):
    """Body for POST /infra/items/{id}/vault/access."""
    user_id: str = Field(..., min_length=1, max_length=64)
    can_manage: bool = False


class VaultAccessCheck(ResponseModel):
    """The caller's standing on an infra item's vault."""
    has_access: bool
    can_manage: bool
