"""modules / matching / models / output: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.modules.matching.models.scenario import MatchedThreatScenario


class MatchingOutput(ContractModel):
    scenarios: list[MatchedThreatScenario]
