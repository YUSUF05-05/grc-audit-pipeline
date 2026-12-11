"""Operation and correlation context of one delivery."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Request:
    message_id: str
    correlation_id: str
    operation: str
    sender_id: str
    target_id: str
    data_id: str
    parent_id: str | None = None
