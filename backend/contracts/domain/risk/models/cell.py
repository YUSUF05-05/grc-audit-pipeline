"""domain / risk / models / cell: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.rating import score_to_rating
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator


class HeatmapCell(BaseModel):
    """Single cell at (likelihood, impact) in the 4x4 risk matrix."""

    model_config = ConfigDict(extra="forbid")

    likelihood: int = Field(..., ge=1, le=4)
    impact: int = Field(..., ge=1, le=4)
    score: int = Field(..., ge=1, le=16)
    rating: RiskRating
    count: int = Field(..., ge=0)
    risk_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_cell_invariants(self) -> HeatmapCell:
        """Verify cell score, rating, and count match coordinates and risk list."""
        expected_score = self.likelihood * self.impact
        if self.score != expected_score:
            raise ValueError(
                f"HeatmapCell({self.likelihood}, {self.impact}): score {self.score} != {expected_score}."
            )
        expected_rating = score_to_rating(self.score)
        if self.rating != expected_rating:
            raise ValueError(
                f"HeatmapCell({self.likelihood}, {self.impact}): rating {self.rating.value} != {expected_rating.value}."
            )
        if self.count != len(self.risk_ids):
            raise ValueError(
                f"HeatmapCell({self.likelihood}, {self.impact}): count {self.count} != len(risk_ids) {len(self.risk_ids)}."
            )
        return self
