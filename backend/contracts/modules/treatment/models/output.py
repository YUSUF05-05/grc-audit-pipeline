"""modules / treatment / models / output: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.domain.treatment.models.card import ControlAuditCard
from backend.contracts.domain.treatment.models.item import RTPItem


class TreatmentOutput(ContractModel):
    rtp: list[RTPItem]
    audit_cards: list[ControlAuditCard]
