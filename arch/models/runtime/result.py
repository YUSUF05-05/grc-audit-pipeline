"""Coordination outcome; only a committed receipt confirms a proposed write."""

from dataclasses import dataclass
from typing import Literal

from arch.models.orchestrator.decision import Decision
from arch.models.orchestrator.error import CoreError
from arch.models.runtime.error import CoordinationError
from arch.models.storage.commit import Commit
from arch.models.storage.conflict import Conflict
from arch.models.storage.error import StorageError
from arch.models.storage.transaction import Transaction


@dataclass(frozen=True, slots=True)
class Coordination:
    status: Literal["committed", "unchanged", "rejected", "pending"]
    request_id: str | None
    decision: Decision | None = None
    receipt: Commit | None = None
    transaction: Transaction | None = None
    error: CoordinationError | CoreError | StorageError | None = None
    conflict: Conflict | None = None
    conflicts: int = 0
