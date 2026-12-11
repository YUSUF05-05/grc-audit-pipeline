"""events / models / progress: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.types import NonEmptyText
from backend.contracts.events.models.base import TaskEventBase
from pydantic import Field
from typing import Literal


class TaskProgress(TaskEventBase):
    event_type: Literal["task.progress"] = "task.progress"
    progress_percent: int = Field(ge=0, le=100, strict=True)
    message: NonEmptyText | None = None
