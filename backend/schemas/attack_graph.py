"""Request bodies for the attack-graph routes (they took raw ``dict`` bodies,
validated by hand: no 422 field errors, no length limits, empty OpenAPI)."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from schemas.base import ResponseModel, Timestamp
from schemas.user_ref import UserRef
from schemas._field_limits import (
    DESCRIPTION,
    GRAPH_NODE_ID,
    GRAPH_NODE_TYPE,
    MAX_GRAPH_NODES,
    NAME,
    NARROW_LABEL,
)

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


class GraphLayoutCreate(_CappedPositions):
    positions: Positions = Field(..., min_length=1)
    name: str = Field("Unnamed Layout", min_length=1, max_length=NAME)
    make_active: bool = True


class GraphLayoutUpdate(_CappedPositions):
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    positions: Optional[Positions] = None


class GraphLayoutPin(_CappedPositions):
    positions: Positions = Field(..., min_length=1)


class AttackerCreate(BaseModel):
    name: str = Field("Threat Actor", min_length=1, max_length=NAME)
    point_of_presence: str = Field("External", min_length=1, max_length=NARROW_LABEL)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)


class AttackerUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=NAME)
    point_of_presence: Optional[str] = Field(None, min_length=1, max_length=NARROW_LABEL)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)


class AttackerEdgeCreate(BaseModel):
    target_node_id: str = Field(..., min_length=1, max_length=GRAPH_NODE_ID)
    target_node_type: str = Field("testcase", min_length=1, max_length=GRAPH_NODE_TYPE)


# ── Responses ───────────────────────────────────────────────────────────


class GraphNode(ResponseModel):
    id: str
    type: str
    data: dict[str, Any]  # label, subtitle, entityId + per-type fields


class GraphEdge(ResponseModel):
    id: str
    source: str
    target: str
    label: Optional[str] = None
    kind: Optional[str] = None


class AttackGraph(ResponseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    pinned_positions: Optional[dict[str, Any]] = None  # the active layout's, node id -> {x, y}
    pinned_by: Optional[str] = None
    pinned_at: Optional[Timestamp] = None
    # Who, by name (filled in by utils.user_refs for any route returning this).
    pinned_by_username: Optional[str] = None
    pinned_by_full_name: Optional[str] = None
    pinned_by_profile_photo: Optional[str] = None


class LayoutSummary(UserRef("pinned_by"), ResponseModel):
    id: str
    name: str
    is_active: bool
    pinned_at: Optional[Timestamp] = None


class AttackerNodeResponse(ResponseModel):
    id: str
    name: str
    point_of_presence: Optional[str] = None


class AttackerEdgeResponse(ResponseModel):
    id: str
    attacker_node_id: str
    target_node_id: str
    target_node_type: str
