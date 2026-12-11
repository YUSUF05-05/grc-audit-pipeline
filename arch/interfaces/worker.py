"""Shared communication contract, independent of a backend implementation."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from arch.models.message.data import Data
from arch.models.message.delivery import Delivery
from arch.models.message.receipt import Receipt
from arch.models.message.request import Request
from arch.models.worker.generic import Worker


@runtime_checkable
class WorkerInterface(Protocol):
    """Communication through orchestrator-supplied bindings.

    recv reads this worker's assigned stream and consumes a valid delivery's
    request/data entries. send initiates a delivery; transfer creates a new
    delivery preserving the supplied request's correlation/parent context.
    Destinations come from the caller, never from workflow decisions here.

    Runtime protocol checks verify member presence, not signatures or payloads.
    """

    worker: Worker

    async def send(self, workerId: str, req: Request, data: Data) -> Receipt: ...

    async def recv(self, workerId: str) -> Delivery: ...

    async def transfer(self, workerId: str, req: Request, data: Data) -> Receipt: ...
