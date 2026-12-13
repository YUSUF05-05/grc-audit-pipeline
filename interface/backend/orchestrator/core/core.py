"""Workflow decisions requested by Orchestrator Control."""

from typing import Protocol

from model.backend.orchestrator.core import Decision, State
from model.src.stream import JSONValue, Request


class Core(Protocol):
    def decide(self, state: State, event: Request) -> Decision:
        """Choose the next operation and destination, if a step is ready."""
        ...

    def prepare(self, state: State, results: dict[str, JSONValue]) -> JSONValue:
        """Prepare the next worker's input from the completed steps."""
        ...
