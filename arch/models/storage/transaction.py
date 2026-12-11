"""One replayable state/action write and optional completion of an earlier action."""

from dataclasses import dataclass

from arch.models.orchestrator.decision import Decision
from arch.models.storage.completion import Completion


@dataclass(frozen=True, slots=True)
class Transaction:
    id: str
    request_id: str
    decision: Decision | None = None
    completion: Completion | None = None
