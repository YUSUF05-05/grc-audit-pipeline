"""Receipt for a recorded cancellation request; execution may still be running."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Cancellation:
    request_id: str
    correlation_id: str
    requested_at: datetime
    reason: str | None = None
