"""Addressed payload storage shared between processes."""

from multiprocessing.managers import DictProxy

from model.src.stream import Data


class DataPool:
    def __init__(self, entries: DictProxy) -> None:
        """Use the shared dictionary owned by the application's manager."""
        self._entries = entries

    def put(self, data: Data) -> None:
        """Store an addressed payload by its data ID."""
        self._entries[data.data_id] = data

    def get(self, data_id: str) -> Data:
        """Retrieve the addressed entry for the caller to check."""
        return self._entries[data_id]
