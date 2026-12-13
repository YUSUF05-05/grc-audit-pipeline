"""Input data for this domain or worker."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from model.backend.risk.risk import RiskItem
from model.backend.system.organization import OrganizationContext


class TreatmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_context: OrganizationContext
    risk_evaluation: list[RiskItem]
