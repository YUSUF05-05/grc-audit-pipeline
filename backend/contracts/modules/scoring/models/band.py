"""modules / scoring / models / band: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.rating import RiskRating
from pydantic import Field


class SeverityBand(ContractModel):
    rating: RiskRating
    max_score: int = Field(ge=1, le=16, strict=True)
