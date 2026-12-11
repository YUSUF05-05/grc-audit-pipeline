"""events / models / completed: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.payload import PayloadReference
from backend.contracts.events.models.base import TaskEventBase
from typing import Literal


class TaskCompleted(TaskEventBase):
    event_type: Literal["task.completed"] = "task.completed"
    output_ref: PayloadReference
