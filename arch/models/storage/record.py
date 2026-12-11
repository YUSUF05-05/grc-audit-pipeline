"""Durable action identity, ordering, ownership and confirmed effect evidence."""

from dataclasses import dataclass
from datetime import datetime

from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.transfer import Transfer
from arch.models.storage.lease import Lease
from arch.models.storage.status import ActionState


@dataclass(frozen=True, slots=True)
class Record:
    request_id: str
    action: Dispatch | Transfer | Stop | Finish
    revision: int
    position: int
    created_at: datetime
    state: ActionState = ActionState.PENDING
    claim_number: int = 0
    lease: Lease | None = None
    completed_at: datetime | None = None
    outcome: Outcome | None = None
