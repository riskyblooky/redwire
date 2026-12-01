"""Response models for /automations."""

from __future__ import annotations

from typing import Any, Optional

from schemas.base import ResponseModel, Timestamp


class AutomationRuleResponse(ResponseModel):
    """``conditions`` / ``actions`` are the stored JSON (shaped like the
    request's ConditionSchema / ActionSchema; older rows may carry retired
    keys). ``is_personal``: owned by ``owner_user_id``, notifies only them."""
    id: str
    name: str
    description: Optional[str] = None
    trigger_type: str
    conditions: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    is_enabled: bool
    created_by: Optional[str] = None
    engagement_id: Optional[str] = None
    owner_user_id: Optional[str] = None
    is_personal: bool
    created_at: Optional[Timestamp] = None
    updated_at: Optional[Timestamp] = None
    last_triggered_at: Optional[Timestamp] = None
    trigger_count: int


class TriggerType(ResponseModel):
    value: str
    label: str
    icon: str
    fields: list[str]  # the event fields a condition may test


class TriggerTypes(ResponseModel):
    trigger_types: list[TriggerType]
