"""common / models / error: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import Identifier
from backend.contracts.common.types import NonEmptyText
from pydantic import Field
from pydantic import JsonValue


class ContractError(ContractModel):
    code: Identifier
    message: NonEmptyText
    retryable: bool = False
    details: dict[str, JsonValue] = Field(default_factory=dict)
