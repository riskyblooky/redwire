from pydantic import BaseModel, Field, ConfigDict
from schemas.base import Instant, read_fields
from typing import Optional
from schemas._field_limits import NARROW_LABEL, REGISTRATION_CODE, SHORT_TOKEN

class RegistrationCodeBase(BaseModel):
    code: str = Field(..., max_length=REGISTRATION_CODE)
    label: Optional[str] = Field(None, max_length=NARROW_LABEL)
    max_uses: int = 1
    expires_at: Optional[Instant] = None
    is_active: bool = True

class RegistrationCodeCreate(RegistrationCodeBase):
    # The server generates the code with a CSPRNG and ignores any client-
    # supplied value -- Math.random()-derived codes are predictable from a
    # single observation. Field stays Optional so older clients that still
    # post {"code": ...} don't 422. GHSA-gc2q-wm5m-59xm.
    code: Optional[str] = Field(None, max_length=SHORT_TOKEN)

class RegistrationCodeUpdate(BaseModel):
    label: Optional[str] = Field(None, max_length=NARROW_LABEL)
    max_uses: Optional[int] = None
    expires_at: Optional[Instant] = None
    is_active: Optional[bool] = None

class RegistrationCodeResponse(read_fields(RegistrationCodeBase)):
    id: str
    used_count: int
    created_at: Instant
    created_by: Optional[str] = None  # NULL once the user is deleted

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class RegistrationCodeUserResponse(BaseModel):
    id: str
    username: str
    email: str
    full_name: Optional[str] = None
    created_at: Instant

    model_config = ConfigDict(from_attributes=True)
