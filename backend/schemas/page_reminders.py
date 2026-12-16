"""Page reminders: admin-set banner text per page / engagement tab."""

from typing import Literal, Optional

from pydantic import BaseModel, Field

from utils.page_reminders import TEXT_MAX, TITLE_MAX

Tone = Literal["info", "warning"]


class PageReminderResponse(BaseModel):
    title: str
    text: str
    tone: str


class PageRemindersResponse(BaseModel):
    #: slot key → reminder; only enabled slots with text
    reminders: dict[str, PageReminderResponse]


class PageReminderSlotResponse(BaseModel):
    key: str
    label: str
    group: str
    enabled: bool
    title: str
    text: str
    tone: str
    default_title: str
    default_text: str
    default_tone: str
    default_enabled: bool


class PageReminderSettingsResponse(BaseModel):
    slots: list[PageReminderSlotResponse]
    text_max: int
    title_max: int


class PageReminderUpdate(BaseModel):
    enabled: Optional[bool] = None
    title: Optional[str] = Field(None, max_length=TITLE_MAX)
    text: Optional[str] = Field(None, max_length=TEXT_MAX)
    tone: Optional[Tone] = None


class PageReminderSettingsUpdate(BaseModel):
    #: slot key → the fields to change; slots left out keep their settings
    reminders: dict[str, PageReminderUpdate] = Field(..., max_length=50)
