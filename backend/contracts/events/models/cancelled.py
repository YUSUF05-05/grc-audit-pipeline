"""events / models / cancelled: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.types import NonEmptyText
from backend.contracts.events.models.base import TaskEventBase
from typing import Literal


class TaskCancelled(TaskEventBase):
    event_type: Literal["task.cancelled"] = "task.cancelled"
    reason: NonEmptyText
