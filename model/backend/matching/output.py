"""Worker output data."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from model.backend.matching.scenario import MatchedThreatScenario


class MatchingOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenarios: list[MatchedThreatScenario]
