"""Worker lifecycle snapshot; idle means its existing consumer awaits input."""

from dataclasses import dataclass

from arch.models.supervisor.error import SupervisorError
from arch.models.supervisor.state import WorkerState


@dataclass(frozen=True, slots=True)
class WorkerStatus:
    worker_id: str
    state: WorkerState
    instance_id: str | None = None
    active_message_id: str | None = None
    error: SupervisorError | None = None
