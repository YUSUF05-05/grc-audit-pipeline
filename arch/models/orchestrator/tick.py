"""Evaluate deadlines/retry eligibility using the clock supplied to decide()."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Tick:
    command_id: str
    request_id: str
    correlation_id: str
