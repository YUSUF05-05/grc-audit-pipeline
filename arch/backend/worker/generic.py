"""Asynchronous communication operations with orchestrator-supplied bindings."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from arch.models.message.data import Data
from arch.models.message.delivery import Delivery
from arch.models.message.metadata import Metadata
from arch.models.message.receipt import Receipt
from arch.models.message.request import Request
from arch.models.stream.generic import Stream
from arch.models.worker.generic import Worker


def _text(value: str, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string.")


def _request(request: Request) -> None:
    if not isinstance(request, Request):
        raise TypeError("req must be a Request.")
    for field in ("message_id", "correlation_id", "operation", "sender_id", "target_id", "data_id"):
        _text(getattr(request, field), field)
    if request.parent_id is not None:
        _text(request.parent_id, "parent_id")


def _data(data: Data) -> Data:
    if not isinstance(data, Data):
        raise TypeError("data must be a Data envelope.")
    if not isinstance(data.meta, Metadata):
        raise TypeError("data.meta must be Metadata.")
    for field in ("id", "kind", "schema", "version", "content_type"):
        _text(getattr(data.meta, field), f"metadata.{field}")
    for field in ("encoding", "filename"):
        value = getattr(data.meta, field)
        if value is not None:
            _text(value, f"metadata.{field}")
    if (data.content is None) == (data.reference is None):
        raise ValueError("Data must contain exactly one of content or reference.")
    if data.meta.size is not None and (type(data.meta.size) is not int or data.meta.size < 0):
        raise ValueError("metadata.size must be a nonnegative integer.")
    if data.meta.checksum is not None:
        checksum = data.meta.checksum
        if not isinstance(checksum, str) or len(checksum) != 64 or any(c not in "0123456789abcdef" for c in checksum):
            raise ValueError("metadata.checksum must be a lowercase SHA-256 digest.")
    if data.reference is not None:
        _text(data.reference, "reference")
        return data
    if not isinstance(data.content, bytes):
        raise TypeError("Inline content must be bytes; serialization belongs to the unit.")
    size = len(data.content)
    checksum = hashlib.sha256(data.content).hexdigest()
    if data.meta.size is not None and data.meta.size != size:
        raise ValueError("Payload size does not match metadata.")
    if data.meta.checksum is not None and data.meta.checksum != checksum:
        raise ValueError("Payload checksum does not match metadata.")
    return replace(data, meta=replace(data.meta, size=size, checksum=checksum))


class GenericWorker:
    """Receives locally and delivers to explicit bindings prepared by the orchestrator.

    bindings maps an already-chosen target worker ID to its assigned stream.
    This class performs no discovery, workflow planning or next-hop selection.
    Queue adapters own durability, retention and processing acknowledgements.
    """

    def __init__(self, worker: Worker, bindings: Mapping[str, Stream]) -> None:
        _text(worker.id, "worker.id")
        _text(worker.stream.id, "worker.stream.id")
        for worker_id, stream in bindings.items():
            _text(worker_id, "binding worker ID")
            _text(stream.id, "binding stream ID")
        self.worker = worker
        self._bindings = dict(bindings)

    def _target(self, workerId: str) -> Stream:
        _text(workerId, "workerId")
        if workerId not in self._bindings:
            raise ValueError(f"No orchestrator-supplied binding for worker '{workerId}'.")
        return self._bindings[workerId]

    @staticmethod
    def _receipt(stream: Stream, req: Request, status: Literal["queued", "received"]) -> Receipt:
        return Receipt(
            message_id=req.message_id,
            correlation_id=req.correlation_id,
            stream_id=stream.id,
            sender_id=req.sender_id,
            target_id=req.target_id,
            data_id=req.data_id,
            status=status,
            occurred_at=datetime.now(timezone.utc),
        )

    async def send(self, workerId: str, req: Request, data: Data) -> Receipt:
        stream = self._target(workerId)
        _request(req)
        data = _data(data)
        if req.sender_id != self.worker.id or req.target_id != workerId:
            raise ValueError("Request sender/target must match this worker and the supplied destination.")
        if req.data_id != data.meta.id:
            raise ValueError("Request data_id does not match its payload.")
        # Correlate by message ID: the same immutable data can be sent more than once.
        await stream.data.put(req.message_id, data)
        try:
            await stream.requests.put(req)
        except BaseException:
            # Requires the queue port's non-publishing failure/cancellation contract.
            await asyncio.shield(stream.data.delete(req.message_id))
            raise
        return self._receipt(stream, req, "queued")

    async def recv(self, workerId: str) -> Delivery:
        if workerId != self.worker.id:
            raise ValueError("recv may only read this worker's assigned stream.")
        stream = self.worker.stream
        req = await stream.requests.get()
        try:
            _request(req)
            if req.target_id != workerId:
                raise ValueError("Received request is addressed to a different worker.")
            data = _data(await stream.data.get(req.message_id))
            if data.meta.id != req.data_id:
                raise ValueError("Received request and payload identities do not match.")
            delivery = Delivery(request=req, data=data, receipt=self._receipt(stream, req, "received"))
            # Consume the payload only after the complete delivery is validated.
            # A failed/cancelled delete must retain it, as required by the port.
            await stream.data.delete(req.message_id)
        except BaseException:
            # Restore the request for the orchestrator/adapter to inspect or retry.
            await asyncio.shield(stream.requests.put(req))
            raise
        return delivery

    async def transfer(self, workerId: str, req: Request, data: Data) -> Receipt:
        self._target(workerId)
        _request(req)
        data = _data(data)
        forwarded = replace(
            req,
            message_id=uuid4().hex,
            parent_id=req.message_id,
            sender_id=self.worker.id,
            target_id=workerId,
            data_id=data.meta.id,
        )
        return await self.send(workerId, forwarded, data)
