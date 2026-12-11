"""datasets / models / threats: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.modules.matching.models.threat import ThreatDefinition
from pydantic import Field
from pydantic import model_validator
from typing import Literal


class ThreatCatalog(ContractModel):
    schema_version: Literal["1.0.0"]
    taxonomy_standards: list[str] = Field(default_factory=list)
    threats: list[ThreatDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_ids(self) -> ThreatCatalog:
        _ensure_unique_ids([item.threat_id for item in self.threats], "threat")
        return self
