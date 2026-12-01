"""Scoring models: catalogue, effective policy, evaluation."""

from __future__ import annotations

from pydantic import BaseModel, Field

from schemas._field_limits import SHORT_LABEL
from typing import Any, Dict, List


class ScoringModelSummary(BaseModel):
    id: str
    label: str
    version: str
    source: str
    score_kind: str
    description: str | None = None


class EffectivePolicyResponse(BaseModel):
    allowed: List[ScoringModelSummary]
    default: str
    locked: bool


class EvaluateRequest(BaseModel):
    model_id: str = Field(..., max_length=SHORT_LABEL)
    inputs: Dict[str, Any]
