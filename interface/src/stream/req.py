"""Transport for requests and replies."""

from typing import Protocol

from model.src.stream import Request


class RequestQueue(Protocol):
    def send(self, message: Request) -> None:
        """Publish a message after storing any payload it references."""
        ...

    def recv(self) -> Request:
        """Receive the next message."""
        ...
