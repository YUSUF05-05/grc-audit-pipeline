"""Communication status; this does not report processing completion."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class Receipt:
    message_id: str
    correlation_id: str
    stream_id: str
    sender_id: str
    target_id: str
    data_id: str
    status: Literal["queued", "received"]
    occurred_at: datetime
