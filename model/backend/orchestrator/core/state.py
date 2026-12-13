"""Current workflow position for a job."""

from dataclasses import dataclass


@dataclass(frozen=True)
class State:
    job_id: str
    step: str
    waiting_for: str | None = None
    operation: str | None = None
