"""modules / treatment / models / input: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.domain.risk.models.risk import RiskItem
from backend.contracts.domain.system.models.organization import OrganizationContext


class TreatmentInput(ContractModel):
    organization_context: OrganizationContext
    risk_evaluation: list[RiskItem]
