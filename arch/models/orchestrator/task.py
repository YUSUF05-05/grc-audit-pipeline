"""Current execution attempt and opaque results for one logical phase task."""

from dataclasses import dataclass
from datetime import datetime

from arch.models.message.data import Data
from arch.models.message.receipt import Receipt
from arch.models.message.state import ComputationState
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.progress import TaskState


@dataclass(frozen=True, slots=True)
class Task:
    id: str
    phase_id: str
    state: TaskState = TaskState.BLOCKED
    attempt_number: int = 0
    dispatch_action_id: str | None = None
    dispatch_receipt: Receipt | None = None
    result: Data | None = None
    result_message_id: str | None = None
    completion: ComputationState | None = None
    last_event_sequence: int = 0
    deadline: datetime | None = None
    retry_at: datetime | None = None
    error: CoreError | None = None
    retired_dispatch_ids: tuple[str, ...] = ()
    stop_action_id: str | None = None
    stop_error: CoreError | None = None
