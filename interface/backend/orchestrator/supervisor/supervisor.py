"""Worker registration and startup contract."""

from typing import Protocol

from interface.src.stream import RequestQueue
from model.src.worker import Registration


class Supervisor(Protocol):
    def register(self, worker: Registration) -> RequestQueue:
        """Register the worker, create its inbox, and return it to Control."""
        ...

    def ensure(self, worker_name: str) -> None:
        """Start the worker with its existing inbox if needed.

        A running worker keeps using its inbox. A paused worker stays paused.
        """
        ...

    def stop(self) -> None:
        """Request that running workers exit and wait for them to finish."""
        ...
