"""datasets / models / reference: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import Identifier
from backend.contracts.common.types import Sha256
from pydantic import ConfigDict


class DatasetReference(ContractModel):
    """Assessment-level pin. Every stage receives the same package identity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_id: Identifier
    version: Identifier
    sha256: Sha256
