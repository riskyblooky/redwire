"""Per-user UI preferences (users.ui_preferences) and the first-run setup checklist.

Pins are links the user put at the top of their sidebar: a nav page
(``kind="nav"``, ``key`` = its path) or a record (engagement, finding,
test case, note, vault item, asset, evidence, cleanup artifact; ``key`` =
its id), in the
order the user arranged them. The label (and, for a record inside an
engagement, ``engagement_name``) is a snapshot taken when pinned and
refreshed when the record's page loads; the link is a same-origin path,
never a URL with a scheme or host.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from schemas._field_limits import NAME, SLUG
from schemas.base import ResponseModel, Timestamp

MAX_PINS = 20
PIN_HREF = 300
# Record kinds match frontend lib/sidebar.ts RECORD_KINDS (test_shell_prefs_and_setup checks).
PinKind = Literal["nav", "engagement", "finding", "testcase", "note", "vault_item", "asset", "evidence", "cleanup"]
# Sidebar sections a user can collapse (frontend lib/sidebar.ts SIDEBAR_SECTIONS).
SidebarSection = Literal["pinned", "work", "knowledge", "operations", "admin", "plugins", "recent"]
SIDEBAR_SECTIONS: tuple[str, ...] = SidebarSection.__args__
AcknowledgedStep = Literal["backups"]
# How the API-paged lists page: numbered pages, or rows appended as you
# scroll (frontend lib/list-paging.ts).
ListPaging = Literal["pages", "infinite"]
# The dashboard header's quick actions (frontend lib/quick-actions.ts); each is
# a create flow, shown only to holders of its create permission.
QuickActionId = Literal["finding", "asset", "testcase", "engagement", "note", "vault", "evidence", "cleanup"]
QUICK_ACTION_IDS: tuple[str, ...] = QuickActionId.__args__
MAX_QUICK_ACTIONS = 3
DEFAULT_QUICK_ACTIONS = ["finding", "asset"]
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
    # The record's engagement, shown as the pin's second line (None for nav
    # and engagement pins). Display text only: never used to build a link.
    engagement_name: Optional[str] = Field(None, min_length=1, max_length=NAME)

    @field_validator("href")
    @classmethod
    def _same_origin_path(cls, v: str) -> str:
        if not _SAFE_PATH.match(v):
            raise ValueError("href must be a path on this site (starting with a single /)")
        return v

    @model_validator(mode="after")
    def _engagement_name_on_records_only(self):
        if self.engagement_name is not None and self.kind in ("nav", "engagement"):
            raise ValueError("engagement_name is only for records inside an engagement")
        return self


class UiPreferencesUpdate(BaseModel):
    """PUT /users/me/preferences: a sent field replaces the stored one."""
    model_config = ConfigDict(extra="forbid")

    pins: Optional[list[PinnedItem]] = Field(None, max_length=MAX_PINS)
    setup_checklist_dismissed: Optional[bool] = None
    setup_acknowledged: Optional[list[AcknowledgedStep]] = Field(None, max_length=5)
    # The newest release whose notes this user opened on /changelog (drives the
    # sidebar's What's New dot and the page's "new since your last visit" line).
    changelog_seen_version: Optional[str] = Field(None, max_length=VERSION_STR, pattern=VERSION_PATTERN)
    # Sidebar sections the user collapsed (known ids only).
    collapsed_sections: Optional[list[SidebarSection]] = Field(None, max_length=len(SIDEBAR_SECTIONS))
    list_paging: Optional[ListPaging] = None
    # In the order shown; an empty list hides the quick actions.
    dashboard_quick_actions: Optional[list[QuickActionId]] = Field(None, max_length=MAX_QUICK_ACTIONS)

    @field_validator("dashboard_quick_actions")
    @classmethod
    def _quick_actions_once_each(cls, v):
        if v is not None and len(set(v)) != len(v):
            raise ValueError("each quick action can be picked once")
        return v


class PinRef(BaseModel):
    """A pin by identity: (kind, key)."""
    model_config = ConfigDict(extra="forbid")

    kind: PinKind
    key: str = Field(min_length=1, max_length=SLUG)


class PinAddOp(BaseModel):
    """Pin ``item`` at the end; already pinned is a no-op."""
    model_config = ConfigDict(extra="forbid")
    op: Literal["pin_add"]
    item: PinnedItem


class PinRemoveOp(PinRef):
    """Unpin; not pinned is a no-op."""
    op: Literal["pin_remove"]


class PinRelabelOp(PinRef):
    """Refresh a pin's label (and engagement line); not pinned is a no-op.
    ``engagement_name`` left out keeps the stored one; null clears it."""
    op: Literal["pin_relabel"]
    label: str = Field(min_length=1, max_length=NAME)
    engagement_name: Optional[str] = Field(None, min_length=1, max_length=NAME)


class PinMoveOp(PinRef):
    """Move a pin to just after ``after`` (null: to the top). A pin or anchor
    that isn't in the stored list is a no-op."""
    op: Literal["pin_move"]
    after: Optional[PinRef] = None


class SectionCollapseOp(BaseModel):
    """Collapse or expand one sidebar section (a set, not a toggle)."""
    model_config = ConfigDict(extra="forbid")
    op: Literal["section_collapse"]
    section: SidebarSection
    collapsed: bool


UiPreferencesOp = Annotated[
    Union[PinAddOp, PinRemoveOp, PinRelabelOp, PinMoveOp, SectionCollapseOp],
    Field(discriminator="op"),
]


class UiPreferencesOps(BaseModel):
    """POST /users/me/preferences/ops: operations applied, in order, to the list
    as stored now (not to the caller's copy), so edits from two browsers or
    tabs don't overwrite each other."""
    model_config = ConfigDict(extra="forbid")

    ops: list[UiPreferencesOp] = Field(min_length=1, max_length=MAX_PINS)


class PinnedItemResponse(ResponseModel):
    kind: str
    key: str
    label: str
    href: str
    engagement_name: Optional[str] = None


class UiPreferencesResponse(ResponseModel):
    pins: list[PinnedItemResponse]
    setup_checklist_dismissed: bool
    setup_acknowledged: list[str]
    # Null until the user first opens /changelog.
    changelog_seen_version: Optional[str] = None
    collapsed_sections: list[str] = []
    list_paging: str = "pages"
    dashboard_quick_actions: list[str] = DEFAULT_QUICK_ACTIONS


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
