"""modules / matching / models / input: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.domain.graph.models.graph import CanonicalSystemGraph
from backend.contracts.domain.system.models.input import InformationSystemInput


class MatchingInput(ContractModel):
    system: InformationSystemInput
    system_graph: CanonicalSystemGraph | None = None
