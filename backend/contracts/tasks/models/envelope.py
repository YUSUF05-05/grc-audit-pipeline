"""tasks / models / envelope: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.payload import PayloadReference
from backend.contracts.common.models.reference import ContractReference
from backend.contracts.common.types import Identifier
from backend.contracts.common.version import CONTRACT_VERSION
from backend.contracts.datasets.models.reference import DatasetReference
from pydantic import AwareDatetime
from pydantic import Field


class TaskEnvelope(ContractModel):
    """One delivery attempt. Retry preserves task/idempotency IDs, changes attempt.

    Module IDs are extensible strings, not an enum tied to today's five stages.
    Payloads and generated files stay in storage rather than in queue messages.
    """

    contract_version: Identifier = CONTRACT_VERSION
    assessment_id: Identifier
    task_id: Identifier
    attempt_id: Identifier
    attempt_number: int = Field(ge=1, strict=True)
    module_id: Identifier
    module_version: Identifier
    input_ref: PayloadReference
    output_contract: ContractReference
    dataset: DatasetReference
    idempotency_key: Identifier
    submitted_at: AwareDatetime
