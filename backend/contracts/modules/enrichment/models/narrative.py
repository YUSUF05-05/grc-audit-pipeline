"""modules / enrichment / models / narrative: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import Identifier
from backend.contracts.common.types import NonEmptyText


class CardNarrative(ContractModel):
    """Separate prose supplement: cannot replace scores, control IDs or decisions."""

    card_id: Identifier
    implementation_guidance: NonEmptyText
