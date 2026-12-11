"""One observed event and its resumable request-scoped history cursor."""

from dataclasses import dataclass
from datetime import datetime

from arch.models.message.data import Data


@dataclass(frozen=True, slots=True)
class Event:
    request_id: str
    sequence: int
    recorded_at: datetime
    data: Data
