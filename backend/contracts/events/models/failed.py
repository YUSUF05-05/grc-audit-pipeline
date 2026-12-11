"""events / models / failed: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.error import ContractError
from backend.contracts.events.models.base import TaskEventBase
from typing import Literal


class TaskFailed(TaskEventBase):
    event_type: Literal["task.failed"] = "task.failed"
    error: ContractError
