"""Cancellation intent; confirmation arrives separately from the runtime."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Cancel:
    command_id: str
    request_id: str
    correlation_id: str
    reason: str | None = None
