"""State replacement and effects to commit together before execution."""

from dataclasses import dataclass

from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.state import State
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.transfer import Transfer


@dataclass(frozen=True, slots=True)
class Decision:
    command_id: str
    expected_revision: int | None
    state: State | None
    actions: tuple[Dispatch | Transfer | Stop | Finish, ...] = ()
    error: CoreError | None = None
