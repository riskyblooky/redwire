from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List
from schemas._field_limits import SHORT_DESCRIPTION, SHORT_NAME


class PermissionInfo(BaseModel):
    """Information about a permission."""
    name: str
    value: str
    is_global: bool
    is_engagement: bool


class PermissionCategoryResponse(BaseModel):
    """Permission category with list of permissions."""
    category: str
    permissions: List[PermissionInfo]


class GroupBase(BaseModel):
    """Base group schema."""
    name: str = Field(..., max_length=SHORT_NAME)
    description: str | None = Field(None, max_length=SHORT_DESCRIPTION)


class GroupCreate(GroupBase):
    """Schema for creating a group."""
    pass


class GroupUpdate(GroupBase):
    """Schema for updating a group."""
    pass


class GroupPermissionsUpdate(BaseModel):
    """Schema for updating group permissions."""
    permissions: List[str]


class GroupDetailResponse(BaseModel):
    """Group response with permission details."""
    id: str
    name: str
    description: str | None
    permissions: List[str]
    member_count: int | None = None
    is_system: bool = False
    is_default: bool = False

    model_config = ConfigDict(from_attributes=True)


class EngagementRoleBase(BaseModel):
    """Base engagement role schema."""
    name: str = Field(..., max_length=SHORT_NAME)
    description: str | None = Field(None, max_length=SHORT_DESCRIPTION)


class EngagementRoleCreate(EngagementRoleBase):
    """Schema for creating an engagement role."""
    pass


class EngagementRoleUpdate(EngagementRoleBase):
    """Schema for updating an engagement role."""
    pass


class EngagementRolePermissionsUpdate(BaseModel):
    """Schema for updating role permissions."""
    permissions: List[str]


class EngagementRoleDetailResponse(BaseModel):
    """Role response with permission details."""
    id: str
    name: str
    description: str | None
    permissions: List[str]

    model_config = ConfigDict(from_attributes=True)


# --- Group Schemas ---




class GroupResponse(BaseModel):
    # Plain fields: a response never fails on a stored value the request
    # limits (GroupBase) would refuse.
    id: str
    name: str
    description: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

# --- EngagementRole Schemas ---




class EngagementRoleResponse(BaseModel):
    # Plain fields: a response never fails on a stored value the request
    # limits (EngagementRoleBase) would refuse.
    id: str
    name: str
    description: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

# --- EngagementAssignment Schemas ---

class EngagementAssignmentResponse(BaseModel):
    user_id: str
    engagement_id: str
    role_id: Optional[str] = None
    role: Optional[EngagementRoleResponse] = None

    model_config = ConfigDict(from_attributes=True)

class EngagementAssignmentCreate(BaseModel):
    user_id: str
    role_id: Optional[str] = None
