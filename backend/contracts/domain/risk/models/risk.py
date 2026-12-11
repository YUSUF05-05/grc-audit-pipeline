"""domain / risk / models / risk: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.rating import score_to_rating
from backend.contracts.domain.system.models.cia import CIARequirement
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator


class RiskItem(BaseModel):
    """Evaluated threat scenario scored deterministically on the 4x4 ISO 27005 matrix."""

    model_config = ConfigDict(extra="forbid")

    risk_id: str = Field(..., min_length=1)
    layer: str = Field(..., min_length=1)
    target_asset_ids: list[str] = Field(..., min_length=1)
    target_asset_label: str = Field(..., min_length=1)
    threat_id: str = Field(..., min_length=1)
    threat_title: str = Field(..., min_length=1)
    scenario_description: str = Field(..., min_length=1)
    taxonomy_refs: list[str] = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)
    existing_control_summary: str = Field(..., min_length=1)
    control_maturity: int = Field(..., ge=0, le=4)
    cia_impact: CIARequirement
    impact: int = Field(..., ge=1, le=4)
    base_likelihood: int = Field(..., ge=1, le=4)
    likelihood: int = Field(..., ge=1, le=4)
    score: int = Field(..., ge=1, le=16)
    rating: RiskRating
    exceeds_appetite: bool

    @model_validator(mode="after")
    def validate_scoring_invariants(self) -> RiskItem:
        """Ensure impact, score, and severity rating follow the deterministic formula."""
        if self.impact != self.cia_impact.max_impact:
            raise ValueError(
                f"Risk '{self.risk_id}': impact ({self.impact}) must equal max(C, I, A) ({self.cia_impact.max_impact})."
            )
        expected_score = self.likelihood * self.impact
        if self.score != expected_score:
            raise ValueError(
                f"Risk '{self.risk_id}': score ({self.score}) must equal likelihood * impact ({expected_score})."
            )
        expected_rating = score_to_rating(self.score)
        if self.rating != expected_rating:
            raise ValueError(
                f"Risk '{self.risk_id}': rating ({self.rating.value}) does not match score {self.score} ({expected_rating.value})."
            )
        return self
