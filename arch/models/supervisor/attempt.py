"""Delivery activity and explicit proof of quiescence, not a workflow result."""

from dataclasses import dataclass
from typing import Literal

from arch.models.orchestrator.error import CoreError
from arch.models.supervisor.error import SupervisorError


@dataclass(frozen=True, slots=True)
class Attempt:
    worker_id: str
    message_id: str
    state: Literal["waiting", "running", "cancelling", "completed", "failed", "cancelled", "unknown"]
    quiescent: bool = False
    instance_id: str | None = None
    error: CoreError | SupervisorError | None = None
