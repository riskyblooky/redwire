"""Response models for /engagements/{id}/attack (ATT&CK coverage, AI suggest)."""

from __future__ import annotations

from typing import Literal, Optional

from schemas.base import ResponseModel
from pydantic import BaseModel
from pydantic import Field

from schemas._field_limits import ID_LIST, IdStr


class CoveredFinding(ResponseModel):
    id: str
    title: str
    severity: Optional[str] = None
    status: Optional[str] = None


class CoveredTestcase(ResponseModel):
    id: str
    title: str
    category: Optional[str] = None
    is_executed: bool
    is_successful: Optional[bool] = None


class AttackCoverage(ResponseModel):
    """``*_by_technique``: technique id -> the records mapped to it."""
    mapped_techniques: list[str]
    findings_by_technique: dict[str, list[CoveredFinding]]
    testcases_by_technique: dict[str, list[CoveredTestcase]]
    total_findings: int
    mapped_findings: int
    unmapped_findings: int
    total_testcases: int
    mapped_testcases: int
    unmapped_testcases: int


class SuggestedTechnique(ResponseModel):
    technique_id: str
    reasoning: str


class TechniqueSuggestion(ResponseModel):
    entity_type: Literal["finding", "testcase"]
    entity_id: str
    entity_title: Optional[str] = None
    techniques: list[SuggestedTechnique]
    error: Optional[str] = None  # this record couldn't be mapped


class SuggestResult(ResponseModel):
    """One batch: ``next_skip`` is where the next batch starts (None: done).
    With nothing to map, only ``suggestions`` (empty), ``total`` (0) and
    ``message`` are set."""
    suggestions: list[TechniqueSuggestion]
    total: int
    succeeded: Optional[int] = None
    failed: Optional[int] = None
    first_error: Optional[str] = None
    next_skip: Optional[int] = None
    message: Optional[str] = None



class SuggestRequest(BaseModel):
    finding_ids: list[IdStr] = Field([], max_length=ID_LIST)
    testcase_ids: list[IdStr] = Field([], max_length=ID_LIST)
    source: str = "finding"          # 'finding' | 'testcase'
    include_mapped: bool = False     # re-suggest even for items that already have techniques
    # Batching: process entities[skip:skip+limit] (stable order) and
    # report the total, so a client can walk a large engagement in short
    # requests. Every item in one request (limit omitted) could outlive the
    # proxy's read timeout with a slow model, losing all the results.
    skip: int = Field(0, ge=0)
    limit: Optional[int] = Field(None, ge=1, le=50)
