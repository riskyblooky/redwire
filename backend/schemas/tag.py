from pydantic import BaseModel, Field, ConfigDict
from schemas._field_limits import TAG_COLOR, TAG_NAME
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


class TagResponse(BaseModel):
    id: str
    name: str
    color: Optional[str] = None
    entity_type: str = "finding"
    created_at: Instant

    model_config = ConfigDict(from_attributes=True)
