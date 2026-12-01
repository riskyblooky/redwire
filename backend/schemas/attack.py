"""Response models for /engagements/{id}/attack (ATT&CK coverage, AI suggest)."""

from __future__ import annotations

from typing import Literal, Optional

from schemas.base import ResponseModel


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
