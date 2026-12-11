"""domain / risk / models / heatmap: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.domain.risk.models.cell import HeatmapCell
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator


class HeatmapMatrix(BaseModel):
    """Complete 4x4 risk heatmap containing all 16 (likelihood, impact) cells."""

    model_config = ConfigDict(extra="forbid")

    cells: list[HeatmapCell] = Field(..., min_length=16, max_length=16)

    @model_validator(mode="after")
    def validate_full_grid(self) -> HeatmapMatrix:
        """Verify all 16 unique coordinates (1..4, 1..4) are represented once."""
        coords = {(cell.likelihood, cell.impact) for cell in self.cells}
        expected = {(l_val, i_val) for l_val in range(1, 5) for i_val in range(1, 5)}
        if coords != expected:
            missing = sorted(expected - coords)
            raise ValueError(f"HeatmapMatrix must contain all 16 coordinates; missing {missing}.")
        return self
