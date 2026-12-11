"""datasets / models / controls: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.modules.treatment.models.control import ControlDefinition
from pydantic import Field
from pydantic import model_validator
from typing import Literal


class ControlCatalog(ContractModel):
    schema_version: Literal["1.0.0"]
    standard_references: list[str] = Field(default_factory=list)
    controls: list[ControlDefinition] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_ids(self) -> ControlCatalog:
        _ensure_unique_ids([item.control_id for item in self.controls], "control")
        _ensure_unique_ids([item.control_family for item in self.controls], "control_family")
        return self
