"""Input data for this domain or worker."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from model.backend.graph.graph import CanonicalSystemGraph
from model.backend.system.input import InformationSystemInput


class MatchingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    system: InformationSystemInput
    system_graph: CanonicalSystemGraph | None = None
