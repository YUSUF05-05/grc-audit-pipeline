"""Phase task states, separate from request state and worker availability."""

from enum import Enum


class TaskState(str, Enum):
    BLOCKED = "blocked"
    READY = "ready"
    DISPATCHING = "dispatching"
    QUEUED = "queued"
    RUNNING = "running"
    TIMING_OUT = "timing_out"
    RETRY_WAIT = "retry_wait"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
