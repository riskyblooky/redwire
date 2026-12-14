"""Saved views (personal named filter sets for the global lists)."""

from __future__ import annotations

import re
from typing import Literal, Optional
from urllib.parse import parse_qsl

from pydantic import BaseModel, Field, field_validator

from models.saved_view import SAVED_VIEW_NAME_MAX, SAVED_VIEW_QUERY_MAX
from schemas.base import Instant, ResponseModel

SavedViewResource = Literal["findings", "testcases", "assets", "engagements"]

# A query string as the list page writes it: no fragment, no whitespace or
# control characters, and it parses as key=value pairs.
_BAD_QUERY_CHARS = re.compile(r"[\s#\x00-\x1f\x7f]")


def _clean_name(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("name can't be empty")
    return value


def _clean_query(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.lstrip("?")
    if _BAD_QUERY_CHARS.search(value):
        raise ValueError("query must be a URL query string (no spaces, '#' or control characters)")
    if value:
        try:
            parse_qsl(value, keep_blank_values=True, strict_parsing=True)
        except ValueError:
            raise ValueError("query must be a URL query string (key=value pairs joined by '&')")
    return value


class SavedViewCreate(BaseModel):
    resource: SavedViewResource
    name: str = Field(..., min_length=1, max_length=SAVED_VIEW_NAME_MAX)
    query: str = Field("", max_length=SAVED_VIEW_QUERY_MAX)
    pinned: bool = False

    _name = field_validator("name")(_clean_name)
    _query = field_validator("query")(_clean_query)


class SavedViewUpdate(BaseModel):
    """Partial update: rename, pin / unpin, reorder, or replace the filters."""
    name: Optional[str] = Field(None, min_length=1, max_length=SAVED_VIEW_NAME_MAX)
    query: Optional[str] = Field(None, max_length=SAVED_VIEW_QUERY_MAX)
    pinned: Optional[bool] = None
    sort_order: Optional[int] = Field(None, ge=0, le=100_000)

    _name = field_validator("name")(_clean_name)
    _query = field_validator("query")(_clean_query)


class SavedViewResponse(ResponseModel):
    id: str
    resource: str
    name: str
    query: str
    pinned: bool
    sort_order: int
    created_at: Instant
    updated_at: Instant
