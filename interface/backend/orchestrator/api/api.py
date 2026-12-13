"""API requests routed by Orchestrator Control."""

from typing import Protocol

from model.src.stream import Request


class API(Protocol):
    def handle(self, request: Request) -> Request:
        """Return an immediate reply or a database request for Control to route."""
        ...
