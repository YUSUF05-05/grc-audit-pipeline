"""Per-request computation lifecycle, serialized as ordinary event data."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class ComputationState:
    request_id: str
    correlation_id: str
    worker_id: str
    module_id: str
    module_version: str
    state: Literal["running", "completed", "failed"]
    phase: Literal["input", "process", "output"]
    sequence: int
    occurred_at: datetime
    result_id: str | None = None
    result_message_id: str | None = None
    error_type: str | None = None
    error_message: str | None = None
