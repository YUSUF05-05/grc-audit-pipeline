"""Publish messages to the queue selected by Control."""

from interface.src.stream import DataPool, RequestQueue
from model.src.stream import Data, Request


class Transmit:
    def __init__(self, pool: DataPool) -> None:
        self._pool = pool

    def send(
        self, queue: RequestQueue, message: Request, data: Data | None = None,
    ) -> None:
        """Store any supplied payload before publishing its message."""
        if data is not None:
            if (data.data_id, data.src, data.dest) != (message.data_id, message.src, message.dest):
                raise ValueError("Payload ID, source, and destination must match the message.")
            self._pool.put(data)

        queue.send(message)
