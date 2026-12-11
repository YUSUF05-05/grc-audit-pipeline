"""datasets / models / manifest: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import Identifier
from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.datasets.models.definition import DatasetResourceDefinition
from pydantic import Field
from pydantic import model_validator
from typing import Literal


class DatasetManifest(ContractModel):
    schema_version: Literal["1.0.0"]
    dataset_id: Identifier
    version: Identifier
    resources: tuple[DatasetResourceDefinition, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_unique_resources(self) -> DatasetManifest:
        _ensure_unique_ids([r.resource_id for r in self.resources], "dataset_resource")
        _ensure_unique_ids([r.path for r in self.resources], "dataset_resource_path")
        return self
