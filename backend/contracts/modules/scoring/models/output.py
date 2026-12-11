"""modules / scoring / models / output: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.domain.risk.models.heatmap import HeatmapMatrix
from backend.contracts.domain.risk.models.risk import RiskItem
from backend.contracts.domain.risk.models.summary import AssessmentSummary


class ScoringOutput(ContractModel):
    risk_evaluation: list[RiskItem]
    heatmap: HeatmapMatrix
    summary: AssessmentSummary
