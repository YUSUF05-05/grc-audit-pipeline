"""modules / scoring / models / input: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.domain.system.models.input import InformationSystemInput
from backend.contracts.modules.matching.models.scenario import MatchedThreatScenario


class ScoringInput(ContractModel):
    system: InformationSystemInput
    scenarios: list[MatchedThreatScenario]
