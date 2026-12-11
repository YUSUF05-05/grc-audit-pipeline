"""Effect confirmation to commit atomically with the matching core decision."""

from dataclasses import dataclass

from arch.models.orchestrator.outcome import Outcome
from arch.models.storage.lease import Lease


@dataclass(frozen=True, slots=True)
class Completion:
    lease: Lease
    outcome: Outcome | None = None
