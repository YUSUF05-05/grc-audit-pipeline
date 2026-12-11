"""modules / models / descriptor: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.reference import ContractReference
from backend.contracts.common.types import Identifier


class ModuleDescriptor(ContractModel):
    """Versions and resources a worker must resolve before invoking a module."""

    module_id: Identifier
    module_version: Identifier
    input_contract: ContractReference
    rules_contract: ContractReference
    output_contract: ContractReference
    dataset_resources: tuple[Identifier, ...] = ()
