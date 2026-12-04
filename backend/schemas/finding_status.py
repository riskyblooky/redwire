"""Configurable finding statuses (docs/configurable-statuses.md)."""

from typing import Optional

from pydantic import BaseModel, Field, field_validator, ConfigDict


_HEX = r"^#[0-9a-fA-F]{6}$"
_KEY = r"^[A-Z][A-Z0-9_]{0,49}$"


class FindingStatusResponse(BaseModel):
    key: str
    label: str
    color: str
    sort_order: int
    roles: list[str]
    report_group: str
    #: Findings currently in this status (admin listing only; null otherwise).
    usage: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class FindingStatusRoleResponse(BaseModel):
    role: str
    description: str
    security: bool
    required: bool
    cardinality: str  # "one" | "at_most_one" | "any"


class FindingStatusCatalogResponse(BaseModel):
    statuses: list[FindingStatusResponse]
    roles: list[FindingStatusRoleResponse]
    report_groups: list[str]


class _Roles(BaseModel):
    @field_validator("roles", check_fields=False)
    @classmethod
    def _dedupe(cls, v):
        return None if v is None else list(dict.fromkeys(v))


class FindingStatusCreate(_Roles):
    #: Optional: derived from the label when omitted. Immutable once created.
    key: Optional[str] = Field(None, max_length=50, pattern=_KEY)
    label: str = Field(..., min_length=1, max_length=100)
    color: str = Field("#64748b", max_length=7, pattern=_HEX)
    roles: list[str] = Field(default_factory=list, max_length=20)
    report_group: str = Field("open", max_length=20)


class FindingStatusUpdate(_Roles):
    label: Optional[str] = Field(None, min_length=1, max_length=100)
    color: Optional[str] = Field(None, max_length=7, pattern=_HEX)
    roles: Optional[list[str]] = Field(None, max_length=20)
    report_group: Optional[str] = Field(None, max_length=20)


class FindingStatusOrder(BaseModel):
    keys: list[str] = Field(..., min_length=1, max_length=100)
