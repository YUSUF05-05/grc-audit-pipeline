"""Worker lifecycle states, independent of execution or computation phase state."""

from enum import Enum


class WorkerState(str, Enum):
    REGISTERED = "registered"
    STARTING = "starting"
    IDLE = "idle"
    BUSY = "busy"
    FAILED = "failed"
    STOPPED = "stopped"
