"""A worker's request/data queue bundle, supplied by the orchestrator."""

from dataclasses import dataclass

from arch.interfaces.queue import DataQueue, RequestQueue


@dataclass(frozen=True, slots=True)
class Stream:
    id: str
    requests: RequestQueue
    data: DataQueue
