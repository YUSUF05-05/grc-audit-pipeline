"""modules / treatment / models / policy: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.priority import PriorityLevel
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.types import NonEmptyText
from pydantic import Field
from pydantic import model_validator


class TreatmentPolicy(ContractModel):
    """Declarative values for Walid's adapter; existing Stage 4 remains unchanged."""

    priority_by_rating: dict[RiskRating, PriorityLevel]
    horizon_by_priority: dict[PriorityLevel, NonEmptyText]
    signoff_score_threshold: int = Field(ge=1, le=16, strict=True)

    @model_validator(mode="after")
    def validate_policy_coverage(self) -> TreatmentPolicy:
        if set(self.priority_by_rating) != set(RiskRating):
            raise ValueError("Treatment policy must cover every risk rating.")
        if set(self.horizon_by_priority) != set(PriorityLevel):
            raise ValueError("Treatment policy must cover every priority, including NONE.")
        return self
