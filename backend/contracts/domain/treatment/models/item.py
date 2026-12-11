"""domain / treatment / models / item: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.decision import TreatmentDecision
from backend.contracts.common.models.priority import PriorityLevel
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.rating import score_to_rating
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator


class RTPItem(BaseModel):
    """Prioritized Risk Treatment Plan row mapped 1-to-1 to an evaluated risk."""

    model_config = ConfigDict(extra="forbid")

    risk_id: str = Field(..., min_length=1)
    decision: TreatmentDecision
    iso_27001_controls: list[str] = Field(default_factory=list)
    cis_v8_controls: list[str] = Field(default_factory=list)
    implementation_actions: str = Field(..., min_length=1)
    owner_role: str = Field(..., min_length=1)
    priority: PriorityLevel
    horizon: str = Field(..., min_length=1)
    target_maturity: int = Field(..., ge=0, le=4)
    residual_likelihood: int = Field(..., ge=1, le=4)
    residual_impact: int = Field(..., ge=1, le=4)
    residual_score: int = Field(..., ge=1, le=16)
    residual_rating: RiskRating
    requires_ciso_signoff: bool = False

    @model_validator(mode="after")
    def validate_residual_invariants(self) -> RTPItem:
        """Verify residual score and rating match residual likelihood * residual impact."""
        expected_score = self.residual_likelihood * self.residual_impact
        if self.residual_score != expected_score:
            raise ValueError(
                f"RTP '{self.risk_id}': residual_score ({self.residual_score}) != {expected_score}."
            )
        expected_rating = score_to_rating(self.residual_score)
        if self.residual_rating != expected_rating:
            raise ValueError(
                f"RTP '{self.risk_id}': residual_rating ({self.residual_rating.value}) != {expected_rating.value}."
            )
        return self
