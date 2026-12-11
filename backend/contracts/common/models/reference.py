"""common / models / reference: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import Identifier


class ContractReference(ContractModel):
    name: Identifier
    version: Identifier
