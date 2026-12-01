"""Response model for GET /search."""

from __future__ import annotations

from typing import Optional

from schemas.base import ResponseModel


class SearchHit(ResponseModel):
    id: str
    title: str
    subtitle: str
    description: Optional[str] = None
    status: Optional[str] = None  # engagements, findings
    fields: dict[str, str]  # label -> the text that was searched
    engagement_name: Optional[str] = None
    url: str  # the frontend route to open the hit
    match_count: int


class SearchCategory(ResponseModel):
    category: str  # engagements, findings, assets, testcases, clients, vault, notes, comments
    items: list[SearchHit]


class SearchResults(ResponseModel):
    query: str
    parsed_terms: list[str]  # the free-text terms (field filters removed)
    results: list[SearchCategory]  # categories with no hits are left out
    total: int
