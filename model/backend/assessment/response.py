"""domain / assessment / models / response: shared types with no infrastructure access."""

from __future__ import annotations

from model.backend.graph import CanonicalSystemGraph
from model.backend.risk.heatmap import HeatmapMatrix
from model.backend.risk.risk import RiskItem
from model.backend.risk.summary import AssessmentSummary
from model.backend.system import OrganizationContext
from model.backend.treatment import ControlAuditCard
from model.backend.treatment import RTPItem
from datetime import datetime
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class AssessmentResponse(BaseModel):
    """Full API contract returned by POST/GET /api/v1/assessments and consumed by UI/exporters."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0.0"
    assessment_id: str = Field(..., min_length=1)
    created_at: datetime
    organization_context: OrganizationContext
    summary: AssessmentSummary
    system_graph: CanonicalSystemGraph
    risk_evaluation: list[RiskItem]
    heatmap: HeatmapMatrix
    rtp: list[RTPItem]
    audit_cards: list[ControlAuditCard]
