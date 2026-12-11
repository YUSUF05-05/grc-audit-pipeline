"""Recorded execution state visible to an API caller."""

from dataclasses import dataclass
from datetime import datetime

from arch.models.api.error import APIError
from arch.models.api.state import ExecutionState


@dataclass(frozen=True, slots=True)
class Status:
    request_id: str
    correlation_id: str
    state: ExecutionState
    updated_at: datetime
    progress_percent: int | None = None
    cancellation_requested: bool = False
    error: APIError | None = None
