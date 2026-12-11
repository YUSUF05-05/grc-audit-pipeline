"""Generic execution state vocabulary, independent of any processing workflow."""

from enum import Enum


class ExecutionState(str, Enum):
    ACCEPTED = "accepted"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
