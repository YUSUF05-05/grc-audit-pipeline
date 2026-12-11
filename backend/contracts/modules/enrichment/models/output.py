"""modules / enrichment / models / output: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.error import ContractError
from backend.contracts.modules.enrichment.models.mode import EnrichmentMode
from backend.contracts.modules.enrichment.models.narrative import CardNarrative


class EnrichmentOutput(ContractModel):
    mode: EnrichmentMode
    narratives: list[CardNarrative]
    fallback_reason: ContractError | None = None
