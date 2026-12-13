"""Risk treatment plan rows."""

from __future__ import annotations

from model.backend.treatment.decision import TreatmentDecision
from model.backend.treatment.priority import PriorityLevel
from model.backend.risk.rating import RiskRating
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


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
