"""datasets / models / resource: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.payload import PayloadReference
from backend.contracts.common.types import Identifier


class DatasetResource(ContractModel):
    resource_id: Identifier
    payload: PayloadReference
