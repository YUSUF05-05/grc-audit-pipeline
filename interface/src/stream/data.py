"""Access to the shared pool of addressed payloads."""

from typing import Protocol

from model.src.stream import Data


class DataPool(Protocol):
    def put(self, data: Data) -> None:
        """Store data before publishing a message that references it."""
        ...

    def get(self, data_id: str) -> Data:
        """Retrieve the entry so the receiver can check its destination."""
        ...
