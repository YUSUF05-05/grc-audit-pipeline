"""modules / export / models / rules: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import Identifier


class ExportRules(ContractModel):
    template_id: Identifier
    template_version: Identifier
