"""domain / risk / models / cell: shared types with no infrastructure access."""

from __future__ import annotations

from model.backend.risk.rating import RiskRating
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class HeatmapCell(BaseModel):
    """Single cell at (likelihood, impact) in the 4x4 risk matrix."""

    model_config = ConfigDict(extra="forbid")

    likelihood: int = Field(..., ge=1, le=4)
    impact: int = Field(..., ge=1, le=4)
    score: int = Field(..., ge=1, le=16)
    rating: RiskRating
    count: int = Field(..., ge=0)
    risk_ids: list[str] = Field(default_factory=list)
