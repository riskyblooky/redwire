"""Request / response models for anonymous usage analytics (/usage, /admin/usage)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field
from schemas._field_limits import IDENTIFIER

from schemas.base import ResponseModel


class UsageEvent(BaseModel):
    k: str = Field(..., max_length=IDENTIFIER)
    t: Literal["VIEW", "CLICK"]
    n: int = Field(1, ge=1, le=1000)


class UsageEventBatch(BaseModel):
    events: list[UsageEvent] = Field(default_factory=list, max_length=100)


class UsageConfig(ResponseModel):
    enabled: bool


class UsageSettings(ResponseModel):
    enabled: bool
    retention_days: int


class UsageSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    retention_days: Optional[int] = Field(None, ge=0, le=3650)  # 0 keeps everything


class UsageActive(ResponseModel):
    users_7d: Optional[int] = None
    users_30d: Optional[int] = None
    peak_users_30d: Optional[int] = None


class UsageFeature(ResponseModel):
    key: str
    kind: str
    events: int
    last_day: Optional[str] = None
    weekly: list[int]
    users_7d: Optional[int] = None
    users_30d: Optional[int] = None
    peak_users_30d: Optional[int] = None


class UsageSummary(ResponseModel):
    enabled: bool
    days: int
    since: str
    until: str
    people_available: bool
    active: UsageActive
    features: list[UsageFeature]


class UsagePurged(ResponseModel):
    deleted_rows: int
