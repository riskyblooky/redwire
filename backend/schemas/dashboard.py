"""Response models for /dashboard (widgets, layout, query results)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import Field

from schemas.base import ResponseModel
from fastapi import Query
from pydantic import BaseModel
from schemas._field_limits import MAX_LIST_LIMIT
from typing import List


class Widget(ResponseModel):
    id: str
    name: str
    description: Optional[str] = None
    widget_type: str
    data_source: str
    size: str
    category: str
    icon: Optional[str] = None
    config: dict[str, Any]  # free-form, per widget_type / data_source
    is_system: bool
    is_active: bool


class LayoutEntry(ResponseModel):
    widget_id: str
    x: int = 0
    y: int = 0
    w: int = 1
    h: int = 1


class DashboardLayout(ResponseModel):
    layout: list[LayoutEntry]
    is_default: bool  # no saved layout: this is DEFAULT_LAYOUT


class QueryResult(ResponseModel):
    """One query's chart data. ``data`` rows depend on ``mode``: standard
    ``{label, value[, labels, dims]}``, time_series ``{date, value}``,
    multi_series ``{date, <series>: value, ...}``. An unconfigured widget
    answers ``{"data": []}`` with no mode."""
    data: list[dict[str, Any]]
    mode: Optional[Literal["standard", "time_series", "multi_series"]] = None
    group_by: Optional[list[str]] = None
    series: Optional[list[str]] = None


class CompositeResult(ResponseModel):
    results: list[QueryResult]
    mode: Literal["composite"] = "composite"


class MultiQueryResult(ResponseModel):
    results: list[QueryResult]


class TableSchema(ResponseModel):
    group_by: list[str]
    aggregate: list[str]
    date_columns: list[str]
    filter_columns: list[str]
    series_by: list[str]
    sensitive: bool


class QuerySchema(ResponseModel):
    tables: list[str]
    schema_: dict[str, TableSchema] = Field(alias="schema")  # "schema" shadows BaseModel.schema
    aggregations: list[str]
    filter_operators: list[str]
    date_ranges: list[str]
    time_buckets: list[str]
    sensitive_tables: list[str]
    custom_field_labels: dict[str, str]  # "cf:<key>" -> label


class ComputedMetric(ResponseModel):
    key: str
    label: str
    value: float
    icon: str
    format: Literal["number", "percent", "score"]


class ComputedMetrics(ResponseModel):
    metrics: list[ComputedMetric]


class StatsPage(ResponseModel):
    id: str
    name: str
    icon: Optional[str] = None
    position: int
    layout: list[LayoutEntry]
    is_system: bool
    is_active: bool



class WidgetCreate(BaseModel):
    name: str = Field(..., max_length=255)
    description: Optional[str] = Field(None, max_length=2000)
    widget_type: str = Field(..., max_length=64)
    data_source: str = Field(..., max_length=128)
    size: str = Field("medium", max_length=16)
    category: str = Field("custom", max_length=64)
    icon: Optional[str] = Field(None, max_length=64)
    config: Optional[dict] = None


class WidgetUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=255)
    description: Optional[str] = Field(None, max_length=2000)
    widget_type: Optional[str] = Field(None, max_length=64)
    data_source: Optional[str] = Field(None, max_length=128)
    size: Optional[str] = Field(None, max_length=16)
    category: Optional[str] = Field(None, max_length=64)
    icon: Optional[str] = Field(None, max_length=64)
    config: Optional[dict] = None
    is_active: Optional[bool] = None


class DashboardLayoutItem(BaseModel):
    widget_id: str
    x: int = 0
    y: int = 0
    w: int = 1
    h: int = 1


class DashboardLayoutUpdate(BaseModel):
    layout: List[DashboardLayoutItem]


class QueryFilter(BaseModel):
    column: str = Field(..., max_length=64)
    operator: str = Field("eq", max_length=16)  # covers up to is_not_null
    value: str = Field("", max_length=512)


class MultiQueryPreviewRequest(BaseModel):
    """Multiple parallel sub-queries used by compositional widgets
    (ratio / percentage / delta / overlay). Each entry gets executed
    independently; the frontend combines the results per widget type.
    """
    queries: List["QueryPreviewRequest"] = Field(..., min_length=1, max_length=6)


class QueryPreviewRequest(BaseModel):
    table: str = Field(..., max_length=64)
    # ``group_by`` accepts either a single column (back-compat) or a list
    # for 2D pivots ("severity × status"). Every column must be in the
    # table's group_by allowlist. Single-string form is normalised into
    # a 1-element list inside _build_query.
    group_by: str | List[str] = Field(...)
    aggregation: str = Field("count", max_length=16)
    value_column: str = Field("id", max_length=64)
    filters: Optional[List[QueryFilter]] = None
    limit: int = Query(50, ge=1, le=MAX_LIST_LIMIT)
    # ── Advanced fields ──
    date_column: Optional[str] = Field(None, max_length=64)       # column to filter/bucket on
    date_range: Optional[str] = Field(None, max_length=16)        # "7d", "30d", "90d", "quarter", "year", "all"
    date_start: Optional[str] = Field(None, max_length=32)        # custom start (ISO date)
    date_end: Optional[str] = Field(None, max_length=32)          # custom end (ISO date)
    time_bucket: Optional[str] = None       # "day", "week", "month" → time-series
    series_by: Optional[str] = None
