"""Versioned workflow execution snapshot; persistence is supplied by runtime."""

from dataclasses import dataclass

from arch.models.api.state import ExecutionState
from arch.models.message.data import Data
from arch.models.orchestrator.task import Task
from arch.models.orchestrator.workflow import Workflow


@dataclass(frozen=True, slots=True)
class State:
    request_id: str
    correlation_id: str
    workflow: Workflow
    input: Data
    state: ExecutionState
    tasks: tuple[Task, ...]
    revision: int = 0
    cancellation_requested: bool = False
    seen_commands: tuple[str, ...] = ()
    seen_messages: tuple[str, ...] = ()
    cancellation_reason: str | None = None
