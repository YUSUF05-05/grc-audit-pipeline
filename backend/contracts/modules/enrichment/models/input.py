"""modules / enrichment / models / input: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.domain.system.models.input import InformationSystemInput
from backend.contracts.domain.treatment.models.card import ControlAuditCard
from backend.contracts.domain.treatment.models.item import RTPItem


class EnrichmentInput(ContractModel):
    system: InformationSystemInput
    rtp: list[RTPItem]
    audit_cards: list[ControlAuditCard]
