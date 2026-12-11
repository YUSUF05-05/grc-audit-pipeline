"""Runtime executor identity and action lease duration, never workflow routes."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DispatcherConfig:
    owner_id: str
    lease_seconds: float = 30.0
