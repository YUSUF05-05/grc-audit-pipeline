"""modules / matching / models / rule: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.exposure import ExposureLevel
from backend.contracts.modules.matching.models.conditions import FlowConditions
from backend.contracts.modules.matching.types import MatchMode
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator
from typing import Optional


class MappingRule(BaseModel):
    """Declarative rule mapping IS assets and flows to a ThreatDefinition."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(..., min_length=1)
    threat_id: str = Field(..., min_length=1)
    priority: int = Field(..., ge=1)
    match_mode: MatchMode = "per_asset"
    asset_types: list[str] = Field(default_factory=list)
    asset_keywords: list[str] = Field(default_factory=list)
    exposures: list[ExposureLevel] = Field(default_factory=list)
    min_cia: Optional[int] = Field(default=None, ge=1, le=4)
    max_existing_maturity: Optional[int] = Field(default=None, ge=0, le=4)
    flow_conditions: Optional[FlowConditions] = None
    rationale: str = Field(..., min_length=1)

    @field_validator("exposures", mode="before")
    @classmethod
    def normalize_exposures(cls, value: object) -> object:
        """Accept lowercase exposure names matching ExposureLevel."""
        if isinstance(value, list):
            return [item.strip().lower() if isinstance(item, str) else item for item in value]
        return value
