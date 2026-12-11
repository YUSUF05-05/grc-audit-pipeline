"""Fenced ownership of one action for execution or uncertain-effect recovery."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


@dataclass(frozen=True, slots=True)
class Lease:
    request_id: str
    action_id: str
    owner_id: str
    generation: int
    token: str
    acquired_at: datetime
    expires_at: datetime
    mode: Literal["execute", "reconcile"] = "execute"
