"""Inputs to deterministic risk scoring."""

from pydantic import BaseModel, ConfigDict

from model.backend.matching import MatchedThreatScenario
from model.backend.system import InformationSystemInput


class ScoringInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    system: InformationSystemInput
    scenarios: list[MatchedThreatScenario]
