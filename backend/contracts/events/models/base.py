"""events / models / base: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import Identifier
from backend.contracts.common.version import CONTRACT_VERSION
from pydantic import AwareDatetime
from pydantic import Field


class TaskEventBase(ContractModel):
    contract_version: Identifier = CONTRACT_VERSION
    event_id: Identifier
    assessment_id: Identifier
    task_id: Identifier
    attempt_id: Identifier
    module_id: Identifier
    # Monotonic within an assessment; allocated by the durable event writer.
    sequence: int = Field(ge=1, strict=True)
    occurred_at: AwareDatetime
