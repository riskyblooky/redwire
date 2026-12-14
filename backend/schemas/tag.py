from pydantic import BaseModel, Field, ConfigDict
from schemas._field_limits import TAG_COLOR, TAG_NAME, UUID_FIELD
from schemas.base import Instant
from typing import Optional, Literal

TagEntityType = Literal["finding", "testcase", "engagement"]


class TagCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=TAG_NAME)
    color: Optional[str] = Field(None, max_length=TAG_COLOR)
    entity_type: TagEntityType = "finding"


class TagUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=TAG_NAME)
    color: Optional[str] = Field(None, max_length=TAG_COLOR)


class TagMerge(BaseModel):
    """POST /tags/{tag_id}/merge: the tag every association moves to."""
    into_tag_id: str = Field(..., min_length=1, max_length=UUID_FIELD)


class TagUsage(BaseModel):
    """How many records carry a tag, counting only records in engagements
    the caller can view (GET /tags?with_usage=true)."""
    findings: int = 0
    testcases: int = 0
    engagements: int = 0
    total: int = 0


class TagResponse(BaseModel):
    id: str
    name: str
    color: Optional[str] = None
    entity_type: str = "finding"
    created_at: Instant
    # Only with ?with_usage=true.
    usage: Optional[TagUsage] = None

    model_config = ConfigDict(from_attributes=True)
