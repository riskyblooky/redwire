"""Images uploaded into Markdown fields."""

from __future__ import annotations

from schemas.base import ResponseModel


class MarkdownImageResponse(ResponseModel):
    id: str
    url: str  # embed this in the Markdown
    content_type: str
    size_bytes: int
