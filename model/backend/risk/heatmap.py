"""domain / risk / models / heatmap: shared types with no infrastructure access."""

from __future__ import annotations

from model.backend.risk.cell import HeatmapCell
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class HeatmapMatrix(BaseModel):
    """Complete 4x4 risk heatmap containing all 16 (likelihood, impact) cells."""

    model_config = ConfigDict(extra="forbid")

    cells: list[HeatmapCell] = Field(..., min_length=16, max_length=16)
