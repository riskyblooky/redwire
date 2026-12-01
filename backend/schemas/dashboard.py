"""Response models for /dashboard (widgets, layout, query results)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import Field

from schemas.base import ResponseModel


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
