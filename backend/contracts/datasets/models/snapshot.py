"""datasets / models / snapshot: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.datasets.models.reference import DatasetReference
from backend.contracts.datasets.models.resource import DatasetResource
from pydantic import model_validator


class DatasetSnapshot(ContractModel):
    dataset: DatasetReference
    resources: tuple[DatasetResource, ...]

    @model_validator(mode="after")
    def validate_resource_ids(self) -> DatasetSnapshot:
        _ensure_unique_ids([r.resource_id for r in self.resources], "dataset_resource")
        return self
