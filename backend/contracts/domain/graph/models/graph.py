"""domain / graph / models / graph: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.domain.graph.models.edge import GraphEdge
from backend.contracts.domain.graph.models.node import GraphNode
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class CanonicalSystemGraph(BaseModel):
    """Normalized system graph output by Stage 1 for Stage 2 and Mermaid UI."""

    model_config = ConfigDict(extra="forbid")

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    trust_zones: dict[str, list[str]] = Field(default_factory=dict)
