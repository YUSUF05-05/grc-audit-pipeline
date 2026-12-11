"""datasets / models / policy: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.datasets.types import PolicyT
from typing import Generic
from typing import Literal


class PolicyResource(ContractModel, Generic[PolicyT]):
    """Versioned file wrapper for an owner's module-specific rules/policy."""

    schema_version: Literal["1.0.0"]
    data: PolicyT
