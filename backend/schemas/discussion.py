from pydantic import BaseModel, Field, ConfigDict
from typing import Literal, Optional
from models.discussion import ResourceType
from schemas._field_limits import ANCHOR_CONTEXT, DESCRIPTION, IDENTIFIER, THREAD_TITLE, UUID_FIELD
from schemas.base import Instant, ResponseModel
from schemas.user_ref import UserRef

# Anchor for peer-review "highlight" comments — points a thread at a span of text
# inside one field of the resource. See docs/anchored-comments-peer-review.md.
class ThreadAnchor(BaseModel):
    field: str = Field(..., max_length=IDENTIFIER)          # e.g. "description", "steps"
    quote: str = Field(..., max_length=2048)        # highlighted text
    prefix: Optional[str] = Field(None, max_length=ANCHOR_CONTEXT)  # context before the quote
    suffix: Optional[str] = Field(None, max_length=ANCHOR_CONTEXT)  # context after the quote
    occurrence: int = Field(0, ge=0)                # index among identical quotes

class ThreadAnchorResponse(ThreadAnchor):
    status: Optional[str] = None                    # "active" | "orphaned"

# Thread Schemas
class ThreadCreate(BaseModel):
    engagement_id: str = Field(..., max_length=UUID_FIELD)
    resource_type: ResourceType
    resource_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    title: str = Field(..., max_length=THREAD_TITLE)
    anchor: Optional[ThreadAnchor] = None

class ThreadUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=THREAD_TITLE)
    is_resolved: Optional[bool] = None
    anchor: Optional[ThreadAnchor] = None           # auto-refresh on save (§7.4)

class ThreadResponse(BaseModel):
    id: str
    engagement_id: str
    resource_type: ResourceType
    resource_id: Optional[str]
    title: str
    created_by: Optional[str] = None  # NULL once the user is deleted
    created_at: Instant
    is_resolved: bool
    comment_count: Optional[int] = 0
    anchor: Optional[ThreadAnchorResponse] = None

    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

# Comment Schemas
class CommentCreate(BaseModel):
    thread_id: str = Field(..., max_length=UUID_FIELD)
    # GHSA-82jh-8f6p-vgx9: cap body length at the schema layer. The body
    # flows into notify_mentions which runs a regex with O(n) materialized
    # output; without a cap an attacker could drive multi-GB allocations
    # on a single worker. 32 KiB comfortably accommodates a long postmortem.
    content: str = Field(..., max_length=DESCRIPTION)
    is_resolvable: bool = False

class CommentUpdate(BaseModel):
    content: Optional[str] = Field(None, max_length=DESCRIPTION)
    is_resolved: Optional[bool] = None

class CommentResponse(UserRef("created_by"), UserRef("resolved_by")):
    id: str
    thread_id: str
    content: str
    created_at: Instant
    is_resolvable: bool
    is_resolved: bool
    resolved_at: Optional[Instant]

    model_config = ConfigDict(from_attributes=True)

# Activity Log Schemas
class ActivityLogResponse(UserRef("actor")):
    """``actor`` is the user who acted (None once deleted)."""
    id: str
    engagement_id: str
    action: str
    # Stored as a free String on the model (many loggers use types outside the
    # ResourceType enum: spray, user, stats_page, import, …). Typing this as the
    # enum made a single out-of-enum row 500 the entire log fetch.
    resource_type: str
    resource_id: str
    resource_name: Optional[str]
    details: Optional[str]
    created_at: Instant

    model_config = ConfigDict(from_attributes=True)


class FeedChange(ResponseModel):
    field: str
    label: str
    old: Optional[str] = None
    new: Optional[str] = None


class FeedItem(ActivityLogResponse, ResponseModel):
    """An activity-log entry with what changed: ``content_kind`` "diff"
    (``changes``), "text" (``content``, a capped description) or "none"."""
    action_category: str
    content_kind: Literal["diff", "text", "none"]
    content: Optional[str] = None
    changes: list[FeedChange] = []
