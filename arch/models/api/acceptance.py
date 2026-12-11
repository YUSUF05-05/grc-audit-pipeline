"""Receipt for a recorded submission, not a processing-completion notification."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class Acceptance:
    request_id: str
    correlation_id: str
    accepted_at: datetime
    state: Literal["accepted"] = "accepted"
