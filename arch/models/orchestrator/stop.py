"""Request cancellation of one delivery attempt, not the whole worker loop."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Stop:
    action_id: str
    phase_id: str
    target_worker_id: str
    request_message_id: str
