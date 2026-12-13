"""Delivery to the queue selected by Orchestrator Control."""

from typing import Protocol

from interface.src.stream import RequestQueue
from model.src.stream import Data, Request


class Transmit(Protocol):
    def send(
        self, queue: RequestQueue, message: Request, data: Data | None = None,
    ) -> None:
        """Store supplied data in the pool before publishing the message."""
        ...
