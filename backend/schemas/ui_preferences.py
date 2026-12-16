"""Per-user UI preferences (users.ui_preferences) and the first-run setup checklist.

Pins are links the user put at the top of their sidebar: a nav page
(``kind="nav"``, ``key`` = its path) or a record (engagement, finding,
test case; ``key`` = its id). The label is a snapshot taken when pinned;
the link is a same-origin path, never a URL with a scheme or host.
"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from schemas._field_limits import NAME, SLUG
from schemas.base import ResponseModel, Timestamp

MAX_PINS = 20
PIN_HREF = 300
PinKind = Literal["nav", "engagement", "finding", "testcase"]
AcknowledgedStep = Literal["backups"]
# A release number as CHANGELOG.md headings write it ("2.3.0").
VERSION_STR = 32
VERSION_PATTERN = r"^\d{1,6}(\.\d{1,6}){0,3}$"

# A path on this site: one leading slash (``//host`` is protocol-relative,
# a backslash is read as a slash by browsers), then URL-safe characters only.
_SAFE_PATH = re.compile(r"^/(?![/\\])[A-Za-z0-9\-._~/?=&%#]*$")


class PinnedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: PinKind
    key: str = Field(min_length=1, max_length=SLUG)
    label: str = Field(min_length=1, max_length=NAME)
    href: str = Field(min_length=1, max_length=PIN_HREF)

    @field_validator("href")
    @classmethod
    def _same_origin_path(cls, v: str) -> str:
        if not _SAFE_PATH.match(v):
            raise ValueError("href must be a path on this site (starting with a single /)")
        return v


class UiPreferencesUpdate(BaseModel):
    """PUT /users/me/preferences: a sent field replaces the stored one."""
    model_config = ConfigDict(extra="forbid")

    pins: Optional[list[PinnedItem]] = Field(None, max_length=MAX_PINS)
    setup_checklist_dismissed: Optional[bool] = None
    setup_acknowledged: Optional[list[AcknowledgedStep]] = Field(None, max_length=5)
    # The newest release whose notes this user opened on /changelog (drives the
    # sidebar's What's New dot and the page's "new since your last visit" line).
    changelog_seen_version: Optional[str] = Field(None, max_length=VERSION_STR, pattern=VERSION_PATTERN)


class PinnedItemResponse(ResponseModel):
    kind: str
    key: str
    label: str
    href: str


class UiPreferencesResponse(ResponseModel):
    pins: list[PinnedItemResponse]
    setup_checklist_dismissed: bool
    setup_acknowledged: list[str]
    # Null until the user first opens /changelog.
    changelog_seen_version: Optional[str] = None


class SetupStepResponse(ResponseModel):
    id: str
    title: str
    detail: str
    done: bool
    # Where it's fixed: an in-app path (a page, an admin tab, a help section).
    href: Optional[str] = None
    # No data to derive it from (backups run on the host): the viewer marks it done.
    manual: bool = False


class SetupChecklistResponse(ResponseModel):
    steps: list[SetupStepResponse]
    done: int
    total: int
    # The viewer dismissed the card (their own preference).
    dismissed: bool
    generated_at: Timestamp
