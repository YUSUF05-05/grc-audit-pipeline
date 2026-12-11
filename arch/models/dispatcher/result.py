"""One action attempt; completed refers to its durable acknowledgement only."""

from dataclasses import dataclass
from typing import Literal

from arch.models.dispatcher.error import DispatchError
from arch.models.dispatcher.evidence import Evidence
from arch.models.orchestrator.error import CoreError
from arch.models.runtime.result import Coordination
from arch.models.runtime.error import CoordinationError
from arch.models.storage.completion import Completion
from arch.models.storage.error import StorageError
from arch.models.storage.record import Record


@dataclass(frozen=True, slots=True)
class Execution:
    status: Literal["idle", "completed", "released", "pending", "rejected"]
    record: Record | None = None
    evidence: Evidence | None = None
    completion: Completion | None = None
    coordination: Coordination | None = None
    error: DispatchError | CoordinationError | CoreError | StorageError | None = None
