"""modules / matching / models / threat: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.modules.matching.types import CIADimension
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class ThreatDefinition(BaseModel):
    """Canonical threat scenario entry loaded from knowledge_base/threats.yaml."""

    model_config = ConfigDict(extra="forbid")

    threat_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    layer: str = Field(..., min_length=1)
    scenario_description: str = Field(..., min_length=1)
    taxonomy_refs: list[str] = Field(..., min_length=1)
    affected_cia: list[CIADimension] = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)
