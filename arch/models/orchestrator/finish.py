"""Terminal outcome for runtime persistence and API projection."""

from dataclasses import dataclass

from arch.models.api.state import ExecutionState
from arch.models.message.data import Data
from arch.models.orchestrator.error import CoreError


@dataclass(frozen=True, slots=True)
class Finish:
    action_id: str
    state: ExecutionState
    outputs: tuple[Data, ...] = ()
    error: CoreError | None = None
