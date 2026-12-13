"""Progress handling requested by Orchestrator Control."""

from typing import Protocol

from model.src.stream import JSONValue, Request


class Event(Protocol):
    def handle(self, reply: Request, payload: JSONValue = None) -> tuple[str, dict[str, JSONValue]]:
        """Prepare the database operation and data for a worker update."""
        ...
