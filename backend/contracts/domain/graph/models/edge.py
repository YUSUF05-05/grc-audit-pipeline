"""domain / graph / models / edge: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class GraphEdge(BaseModel):
    """Normalized directed data flow edge with trust-boundary annotation."""

    model_config = ConfigDict(extra="forbid")

    src: str = Field(..., min_length=1)
    dst: str = Field(..., min_length=1)
    protocol: str = Field(..., min_length=1)
    auth: str = Field(..., min_length=1)
    data_class: str = Field(..., min_length=1)
    crosses_trust_boundary: bool = False
