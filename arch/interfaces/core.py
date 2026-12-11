"""Pure orchestration decision port; async adapters execute its returned actions."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, TypeAlias, runtime_checkable

from arch.models.orchestrator.cancel import Cancel
from arch.models.orchestrator.decision import Decision
from arch.models.orchestrator.observe import Observe
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.retry import Retry
from arch.models.orchestrator.start import Start
from arch.models.orchestrator.state import State
from arch.models.orchestrator.tick import Tick

Command: TypeAlias = Start | Observe | Cancel | Retry | Tick | Outcome


@runtime_checkable
class CoreInterface(Protocol):
    """Synchronous state-to-decision function, independent of worker implementations.

    now is a timezone-aware runtime-supplied clock value. Implementations validate
    commands/workflow consistency, reject stale attempts and deduplicate delivery.
    No queue, storage, worker-startup, domain computation or waiting occurs here.
    Replayed state/command/clock inputs must produce the same decision/action IDs.
    """

    def decide(self, state: State | None, command: Command, *, now: datetime) -> Decision:
        """Propose a state replacement and explicit actions, or a structured error.

        Start can initialize absent state; other commands require existing state.
        Runtime commits state/actions using expected_revision before executing
        effects, and reports phase action receipts/errors using Outcome commands.
        Runtime protocol checks verify member presence only, not these semantics.
        """
        ...
