"""domain / assessment / models / response: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.common.version import SCHEMA_VERSION
from backend.contracts.domain.graph.models.graph import CanonicalSystemGraph
from backend.contracts.domain.risk.models.heatmap import HeatmapMatrix
from backend.contracts.domain.risk.models.risk import RiskItem
from backend.contracts.domain.risk.models.summary import AssessmentSummary
from backend.contracts.domain.system.models.organization import OrganizationContext
from backend.contracts.domain.treatment.models.card import ControlAuditCard
from backend.contracts.domain.treatment.models.item import RTPItem
from datetime import datetime
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator


class AssessmentResponse(BaseModel):
    """Full API contract returned by POST/GET /api/v1/assessments and consumed by UI/exporters."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    assessment_id: str = Field(..., min_length=1)
    created_at: datetime
    organization_context: OrganizationContext
    summary: AssessmentSummary
    system_graph: CanonicalSystemGraph
    risk_evaluation: list[RiskItem]
    heatmap: HeatmapMatrix
    rtp: list[RTPItem]
    audit_cards: list[ControlAuditCard]

    @model_validator(mode="after")
    def validate_response_consistency(self) -> AssessmentResponse:
        """Verify summary counts, heatmap coordinates, and RTP/card cross-references."""
        risk_ids = [risk.risk_id for risk in self.risk_evaluation]
        _ensure_unique_ids(risk_ids, "risk")
        _ensure_unique_ids([item.risk_id for item in self.rtp], "rtp")
        _ensure_unique_ids([card.card_id for card in self.audit_cards], "audit_card")

        risk_by_id = {risk.risk_id: risk for risk in self.risk_evaluation}

        for item in self.rtp:
            if item.risk_id not in risk_by_id:
                raise ValueError(f"RTP item references unknown risk_id '{item.risk_id}'.")

        for card in self.audit_cards:
            if card.risk_id not in risk_by_id:
                raise ValueError(
                    f"ControlAuditCard '{card.card_id}' references unknown risk_id '{card.risk_id}'."
                )

        threshold = self.organization_context.risk_appetite_threshold
        expected_counts = {
            "total_risks": len(self.risk_evaluation),
            "critical_count": sum(1 for r in self.risk_evaluation if r.rating == RiskRating.CRITICAL),
            "high_count": sum(1 for r in self.risk_evaluation if r.rating == RiskRating.HIGH),
            "medium_count": sum(1 for r in self.risk_evaluation if r.rating == RiskRating.MEDIUM),
            "low_count": sum(1 for r in self.risk_evaluation if r.rating == RiskRating.LOW),
            "above_appetite_count": sum(1 for r in self.risk_evaluation if r.score >= threshold),
        }
        for field_name, expected_val in expected_counts.items():
            actual_val = getattr(self.summary, field_name)
            if actual_val != expected_val:
                raise ValueError(
                    f"AssessmentSummary.{field_name} ({actual_val}) does not match risk_evaluation ({expected_val})."
                )

        cell_map = {(cell.likelihood, cell.impact): list(cell.risk_ids) for cell in self.heatmap.cells}
        seen_in_heatmap: list[str] = []
        for coord, cell_risks in cell_map.items():
            for rid in cell_risks:
                if rid not in risk_by_id:
                    raise ValueError(f"Heatmap cell {coord} references unknown risk_id '{rid}'.")
                risk = risk_by_id[rid]
                if (risk.likelihood, risk.impact) != coord:
                    raise ValueError(
                        f"Risk '{rid}' at ({risk.likelihood}, {risk.impact}) placed in wrong heatmap cell {coord}."
                    )
                seen_in_heatmap.append(rid)

        if len(seen_in_heatmap) != len(risk_ids) or set(seen_in_heatmap) != set(risk_ids):
            raise ValueError("Heatmap risk_ids must match risk_evaluation 1-to-1.")

        return self
