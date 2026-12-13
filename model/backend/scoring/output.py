"""Evaluated risks, heatmap and summary."""

from pydantic import BaseModel, ConfigDict

from model.backend.risk import AssessmentSummary, HeatmapMatrix, RiskItem


class ScoringOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_evaluation: list[RiskItem]
    heatmap: HeatmapMatrix
    summary: AssessmentSummary
