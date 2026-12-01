"""Response models for the /<resource>/facets routes: what a list can be
filtered by, with ``total`` the number of records the facets were counted over."""

from __future__ import annotations

from typing import Optional

from schemas.base import ResponseModel


class CategoryFacets(ResponseModel):
    total: int
    categories: list[str]


class Creator(ResponseModel):
    id: str
    username: str
    full_name: Optional[str] = None
    profile_photo: Optional[str] = None


class CreatorFacets(ResponseModel):
    total: int
    creators: list[Creator]


class TypeFacets(ResponseModel):
    total: int
    types: dict[str, int]


class StatusFacets(ResponseModel):
    total: int
    statuses: dict[str, int]
