"""Explicit request to retry one phase, subject to the execution policy."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Retry:
    command_id: str
    request_id: str
    correlation_id: str
    phase_id: str
