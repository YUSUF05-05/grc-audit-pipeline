"""datasets / models / mappings: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.modules.matching.models.rule import MappingRule
from pydantic import Field
from pydantic import model_validator
from typing import Literal


class MappingCatalog(ContractModel):
    schema_version: Literal["1.0.0"]
    description: str = ""
    rules: list[MappingRule] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_ids(self) -> MappingCatalog:
        _ensure_unique_ids([item.rule_id for item in self.rules], "mapping_rule")
        return self
