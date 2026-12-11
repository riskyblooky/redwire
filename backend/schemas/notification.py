"""Notifications and notification preferences."""

from __future__ import annotations

from pydantic import BaseModel, Field, ConfigDict
from schemas._field_limits import EVENT_TYPE
from schemas.base import Instant, ResponseModel
from schemas.user_ref import UserRef
from typing import Optional


class NotificationResponse(UserRef("actor")):
    """``user_id`` is the recipient; ``actor`` is who caused it."""
    id: str
    user_id: str
    event_type: str
    title: str
    message: Optional[str] = None
    link: Optional[str] = None
    is_read: bool
    engagement_id: Optional[str] = None
    created_at: Instant

    model_config = ConfigDict(from_attributes=True)


class UnreadCount(ResponseModel):
    count: int


class NotificationPreferenceResponse(BaseModel):
    event_type: str
    label: str
    site_muted: bool
    email_muted: bool


class NotificationPreferenceUpdate(BaseModel):
    event_type: str = Field(..., max_length=EVENT_TYPE)
    site_muted: bool
    email_muted: bool
