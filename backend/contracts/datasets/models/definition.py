"""datasets / models / definition: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.reference import ContractReference
from backend.contracts.common.types import Identifier
from pathlib import PurePosixPath
from pydantic import Field
from pydantic import field_validator


class DatasetResourceDefinition(ContractModel):
    """Location and wire schema of a resource inside the source package."""

    resource_id: Identifier
    path: str = Field(min_length=1)
    contract: ContractReference

    @field_validator("path")
    @classmethod
    def validate_relative_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
            raise ValueError("Dataset resource paths must stay relative to the package.")
        if not path.parts or value.endswith("/"):
            raise ValueError("Dataset resource path must name a file.")
        return path.as_posix()
