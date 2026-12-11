"""Immutable receipt returned again when the same transaction is replayed."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Commit:
    transaction_id: str
    request_id: str
    revision: int
    action_ids: tuple[str, ...]
    completed_action_id: str | None
    committed_at: datetime
