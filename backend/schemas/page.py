"""The list envelope: every paged list answers ``{"items": [...], "total": n}``.

``total`` counts the rows matching the filters, ignoring paging (it is also
mirrored in the ``X-Total-Count`` header)."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
