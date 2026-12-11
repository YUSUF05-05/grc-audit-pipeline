"""Supervisor/runner rejection or lifecycle failure data."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SupervisorError:
    code: str
    message: str
    retryable: bool = False
