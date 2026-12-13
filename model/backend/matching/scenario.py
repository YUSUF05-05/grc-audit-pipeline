"""Matched threat scenarios."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from typing import Literal


class MatchedThreatScenario(BaseModel):
    """Stage 2 output consumed by Stage 3 deterministic ISO 27005 risk scoring."""

    model_config = ConfigDict(extra="forbid")

    threat_id: str = Field(..., min_length=1)
    threat_title: str = Field(..., min_length=1)
    layer: str = Field(..., min_length=1)
    scenario_description: str = Field(..., min_length=1)
    taxonomy_refs: list[str] = Field(..., min_length=1)
    affected_cia: list[Literal["C", "I", "A"]] = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)
    target_asset_ids: list[str] = Field(..., min_length=1)
    target_asset_label: str = Field(..., min_length=1)
    matched_rule_id: str = Field(..., min_length=1)
    match_reasons: list[str] = Field(default_factory=list)
