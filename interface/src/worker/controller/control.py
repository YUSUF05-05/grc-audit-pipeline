"""Operations exposed by a worker controller."""

from typing import Literal, Protocol

from model.src.stream import Request


class Control(Protocol):
    def submit(self, request: Request) -> Request:
        """Acknowledge a request once queued, or return a rejection."""
        ...

    def state(self, request_id: str, phase: Literal["accepting", "processing", "submitting"]) -> None:
        """Hand the computation's state update to the Control thread."""
        ...
