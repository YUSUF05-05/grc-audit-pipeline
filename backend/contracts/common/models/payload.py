"""common / models / payload: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.reference import ContractReference
from backend.contracts.common.types import Identifier
from backend.contracts.common.types import Sha256


class PayloadReference(ContractModel):
    """Opaque storage reference, resolved by a worker/repository, never by a module."""

    ref: Identifier
    contract: ContractReference
    sha256: Sha256 | None = None
