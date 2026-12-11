"""Result of executing a phase action, not a computation-completion event."""

from dataclasses import dataclass
from typing import Literal

from arch.models.message.receipt import Receipt
from arch.models.orchestrator.error import CoreError


@dataclass(frozen=True, slots=True)
class Outcome:
    command_id: str
    request_id: str
    correlation_id: str
    action_id: str
    phase_id: str
    outcome: Literal["dispatched", "cancelled", "failed"]
    receipt: Receipt | None = None
    error: CoreError | None = None
