"""Queue operations supplied to the worker by infrastructure adapters."""

from __future__ import annotations

from typing import Protocol

from arch.models.message.data import Data
from arch.models.message.request import Request


class RequestQueue(Protocol):
    """A request channel; failed/cancelled puts must not publish a request."""

    async def put(self, request: Request) -> None: ...

    async def get(self) -> Request: ...


class DataQueue(Protocol):
    """Payload channel indexed by delivery message ID, independently of FIFO order.

    put inserts without overwriting an existing message; a failed/cancelled put
    leaves no new entry. get reads without removing the payload. delete is
    idempotent; a failed/cancelled delete must leave the entry intact. delete
    consumes only the queue entry, never a persistent file referenced by it.
    Persistence and retention of stored files belong to the storage adapter.
    """

    async def put(self, message_id: str, data: Data) -> None: ...

    async def get(self, message_id: str) -> Data: ...

    async def delete(self, message_id: str) -> None: ...
