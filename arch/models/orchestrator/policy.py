"""Execution policy values; decisions are made by the core implementation."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Policy:
    max_attempts: int = 1
    retry_delay_seconds: float = 0.0
    timeout_seconds: float | None = None
