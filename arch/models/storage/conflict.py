"""Revision mismatch: no state, action or completion from the write was applied."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Conflict:
    transaction_id: str
    request_id: str
    expected_revision: int | None
    actual_revision: int | None
