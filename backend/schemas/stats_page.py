"""Custom stats pages and their widget layouts."""

from __future__ import annotations

from pydantic import BaseModel, Field
from schemas._field_limits import FIELD_LABEL, ICON
from typing import List, Optional


class StatsPageLayoutItem(BaseModel):
    widget_id: str
    x: int = 0
    y: int = 0
    w: int = 1
    h: int = 1


class StatsPageCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=FIELD_LABEL)
    icon: Optional[str] = Field(None, max_length=ICON)
    position: Optional[int] = Field(None, ge=0)


class StatsPageUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=FIELD_LABEL)
    icon: Optional[str] = Field(None, max_length=ICON)
    position: Optional[int] = Field(None, ge=0)
    is_active: Optional[bool] = None


class StatsPageLayoutUpdate(BaseModel):
    layout: List[StatsPageLayoutItem]


class PageReorderItem(BaseModel):
    id: str
    position: int = Field(..., ge=0)


class PageReorderRequest(BaseModel):
    pages: List[PageReorderItem] = Field(..., min_length=1)
