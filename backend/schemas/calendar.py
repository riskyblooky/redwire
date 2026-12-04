from pydantic import BaseModel, Field, ConfigDict
from typing import Optional
from datetime import datetime
from schemas._field_limits import (
    DESCRIPTION,
    ENUM_STR,
    NAME,
)
from schemas.base import Instant, ResponseModel, Timestamp, WallClock, WallClockTimestamp, read_fields

class CalendarEventBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    start_time: WallClock
    end_time: WallClock
    location: Optional[str] = Field(None, max_length=NAME)
    is_all_day: bool = False
    event_type: str = Field("EVENT", max_length=ENUM_STR)  # EVENT or OOO

class CalendarEventCreate(CalendarEventBase):
    pass

class CalendarEventUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    start_time: Optional[WallClock] = None
    end_time: Optional[WallClock] = None
    location: Optional[str] = Field(None, max_length=NAME)
    is_all_day: Optional[bool] = None
    event_type: Optional[str] = Field(None, max_length=ENUM_STR)

class CalendarEventResponse(read_fields(CalendarEventBase)):
    id: str
    created_by: Optional[str] = None  # NULL once the user is deleted
    created_at: Instant
    updated_at: Instant
    updated_by: Optional[str] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# ── Feed / availability responses ──────────────────────────────────────



class CalendarUser(ResponseModel):
    id: str
    username: str
    full_name: Optional[str] = None
    role: Optional[str] = None
    profile_photo: Optional[str] = None


class FeedEvent(ResponseModel):
    """An engagement (or one of its phases: ``phase`` set, id
    "<engagement>:<phase>") on the calendar feed."""
    id: str
    engagement_id: str
    title: str
    description: Optional[str] = None
    start: Optional[WallClockTimestamp] = None
    end: Optional[WallClockTimestamp] = None
    type: str
    color: str
    status: Optional[str] = None
    phase: Optional[str] = None
    phase_sort_order: Optional[int] = None
    engagement_start: Optional[WallClockTimestamp] = None
    engagement_end: Optional[WallClockTimestamp] = None
    assigned_users: list[CalendarUser]


class BusyEngagement(ResponseModel):
    id: str
    name: str
    client_name: Optional[str] = None
    start_date: Optional[WallClockTimestamp] = None
    end_date: Optional[WallClockTimestamp] = None
    status: Optional[str] = None
    engagement_type: Optional[str] = None


class OooBlock(ResponseModel):
    id: str
    title: str
    start_time: WallClockTimestamp
    end_time: WallClockTimestamp


class UserSkillLevel(ResponseModel):
    skill_id: str
    skill_name: str
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    level: Optional[int] = None


class TeamMemberAvailability(ResponseModel):
    user: CalendarUser
    engagements: list[BusyEngagement]
    engagement_count: int
    ooo_events: list[OooBlock]
    user_skills: list[UserSkillLevel]


class AssignSuggestion(ResponseModel):
    """Fewest overlapping engagements first; users out of office are left out."""
    user: CalendarUser
    overlapping_count: int
    engagements: list[BusyEngagement]
    ooo_events: list[OooBlock]
