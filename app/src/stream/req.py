"""Request and reply transport between processes."""

from multiprocessing import Queue

from model.src.stream import Request


class RequestQueue:
    def __init__(self) -> None:
        self._queue = Queue()

    def send(self, message: Request) -> None:
        """Put a message on the queue."""
        self._queue.put(message)

    def recv(self, timeout: float | None = None) -> Request:
        """Wait for and consume the next message."""
        return self._queue.get(timeout=timeout)
