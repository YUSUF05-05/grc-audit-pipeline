"""events / models / started: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.events.models.base import TaskEventBase
from typing import Literal


class TaskStarted(TaskEventBase):
    event_type: Literal["task.started"] = "task.started"
