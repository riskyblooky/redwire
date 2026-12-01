"""Request bodies for the attack-graph routes (they took raw ``dict`` bodies,
validated by hand: no 422 field errors, no length limits, empty OpenAPI)."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from schemas._field_limits import DESCRIPTION, MAX_GRAPH_NODES, NAME, SHORT_LABEL, UUID_FIELD

# node id ("testcase-<uuid>", "attacker-<uuid>", ...) -> {"x": .., "y": .., ...}
Positions = dict[str, dict[str, Any]]


class _CappedPositions(BaseModel):
    """GHSA-7x2f-ff7r-h388 #10: a positions dict with millions of keys sank
    the encode-and-store path; a real graph is well under the cap."""

    @field_validator("positions", check_fields=False)
    @classmethod
    def _cap(cls, v: Optional[Positions]) -> Optional[Positions]:
        if v is not None and len(v) > MAX_GRAPH_NODES:
            raise ValueError(f"positions exceeds the {MAX_GRAPH_NODES}-node cap")
        return v


class LayoutCreate(_CappedPositions):
    positions: Positions = Field(..., min_length=1)
    name: str = Field("Unnamed Layout", min_length=1, max_length=NAME)
    make_active: bool = True


class LayoutUpdate(_CappedPositions):
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    positions: Optional[Positions] = None


class LayoutPin(_CappedPositions):
    positions: Positions = Field(..., min_length=1)


class AttackerCreate(BaseModel):
    name: str = Field("Threat Actor", min_length=1, max_length=NAME)
    point_of_presence: str = Field("External", min_length=1, max_length=SHORT_LABEL)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)


class AttackerUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    point_of_presence: Optional[str] = Field(None, min_length=1, max_length=SHORT_LABEL)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)


class AttackerEdgeCreate(BaseModel):
    target_node_id: str = Field(..., min_length=1, max_length=UUID_FIELD + SHORT_LABEL)
    target_node_type: str = Field("testcase", min_length=1, max_length=50)
