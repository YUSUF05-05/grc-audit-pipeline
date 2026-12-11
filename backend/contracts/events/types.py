"""events / types: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.events.models.cancelled import TaskCancelled
from backend.contracts.events.models.completed import TaskCompleted
from backend.contracts.events.models.failed import TaskFailed
from backend.contracts.events.models.progress import TaskProgress
from backend.contracts.events.models.queued import TaskQueued
from backend.contracts.events.models.started import TaskStarted
from pydantic import Field
from typing import Annotated
from typing import Union


TaskEvent = Annotated[
    Union[TaskQueued, TaskStarted, TaskProgress, TaskCompleted, TaskFailed, TaskCancelled],
    Field(discriminator="event_type"),
]
