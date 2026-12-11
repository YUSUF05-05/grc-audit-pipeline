"""modules / enrichment / models / rules: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import NonEmptyText


class EnrichmentRules(ContractModel):
    prompt_template: NonEmptyText
    fallback_template: NonEmptyText
