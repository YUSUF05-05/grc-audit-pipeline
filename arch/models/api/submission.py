"""Client operation and tracking context; internal routing is supplied elsewhere."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Submission:
    operation: str
    correlation_id: str
    idempotency_key: str | None = None
