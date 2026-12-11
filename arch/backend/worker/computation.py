"""Reusable input/process/output lifecycle; all unit behavior is injected."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Generic, Literal, TypeVar
from uuid import uuid4

from arch.interfaces.codec import Codec
from arch.interfaces.computation import Processor
from arch.interfaces.worker import WorkerInterface
from arch.models.message.data import Data
from arch.models.message.delivery import Delivery
from arch.models.message.metadata import Metadata
from arch.models.message.receipt import Receipt
from arch.models.message.request import Request
from arch.models.message.state import ComputationState
from arch.models.worker.computation import Computation

InputT = TypeVar("InputT")
RulesT = TypeVar("RulesT")
OutputT = TypeVar("OutputT")


async def _invoke(function: Callable, *args):
    # Synchronous unit hooks must not block communication on the event loop.
    value = await asyncio.to_thread(function, *args)
    if inspect.isawaitable(value):
        value = await value
    return value


class InputError(ValueError):
    """Keep consumed request context available when decoding/validation fails."""

    def __init__(self, delivery: Delivery, cause: Exception) -> None:
        super().__init__(str(cause))
        self.delivery = delivery
        self.cause = cause


class ComputationWorker(Generic[InputT, RulesT, OutputT]):
    """Uses recv/send only; destinations and pinned rule objects come from its caller.

    Each run keeps context locally, so concurrent requests do not share current
    request/state fields. Injected handlers/codecs must support their chosen
    concurrency. No retry, phase routing or dataset loading happens here.
    """

    def __init__(
        self,
        configuration: Computation,
        communication: WorkerInterface,
        processor: Processor[InputT, RulesT, OutputT],
        codec: Codec,
        *,
        input_type: type[InputT],
        rules_type: type[RulesT],
        output_type: type[OutputT],
    ) -> None:
        for field in (
            "worker_id", "module_id", "module_version", "input_schema", "input_version",
            "output_schema", "output_version", "output_content_type",
        ):
            value = getattr(configuration, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"configuration.{field} must be a nonempty string.")
        if configuration.worker_id != communication.worker.id:
            raise ValueError("Computation and communication worker identities must match.")
        for name, model in (("input_type", input_type), ("rules_type", rules_type), ("output_type", output_type)):
            if not isinstance(model, type):
                raise TypeError(f"{name} must be a concrete Python type.")
        if not callable(getattr(processor, "process", None)):
            raise TypeError("processor must implement process(input, rules).")
        if not all(callable(getattr(codec, method, None)) for method in ("decode", "encode")):
            raise TypeError("codec must implement decode and encode.")
        self.configuration = configuration
        self.communication = communication
        self.processor = processor
        self.codec = codec
        self.input_type = input_type
        self.rules_type = rules_type
        self.output_type = output_type

    async def input(self, localWorkerId: str) -> tuple[Delivery, InputT]:
        delivery = await self.communication.recv(localWorkerId)
        try:
            meta = delivery.data.meta
            if (meta.schema, meta.version) != (
                self.configuration.input_schema, self.configuration.input_version,
            ):
                raise ValueError("Received payload schema/version does not match the unit's input contract.")
            value = await _invoke(self.codec.decode, delivery.data, self.input_type)
            if not isinstance(value, self.input_type):
                raise TypeError("Decoded object does not match the declared input type.")
        except Exception as exc:
            raise InputError(delivery, exc) from exc
        return delivery, value

    async def process(self, input: InputT, rules: RulesT) -> OutputT:
        if not isinstance(input, self.input_type):
            raise TypeError("Input does not match the declared input type.")
        if not isinstance(rules, self.rules_type):
            raise TypeError("Rules do not match the declared rules type.")
        result = await _invoke(self.processor.process, input, rules)
        if not isinstance(result, self.output_type):
            raise TypeError("Processor result does not match the declared output type.")
        return result

    async def output(self, targetWorkerId: str, req: Request, data: Data) -> Receipt:
        return await self.communication.send(targetWorkerId, req, data)

    def _request(self, target: str, source: Request, data: Data, operation: str) -> Request:
        return Request(
            message_id=uuid4().hex,
            correlation_id=source.correlation_id,
            operation=operation,
            sender_id=self.configuration.worker_id,
            target_id=target,
            data_id=data.meta.id,
            parent_id=source.message_id,
        )

    async def _state(
        self,
        target: str,
        req: Request,
        state: Literal["running", "completed", "failed"],
        phase: Literal["input", "process", "output"],
        sequence: int,
        *,
        result: Receipt | None = None,
        error: Exception | None = None,
    ) -> Receipt:
        event = ComputationState(
            request_id=req.message_id,
            correlation_id=req.correlation_id,
            worker_id=self.configuration.worker_id,
            module_id=self.configuration.module_id,
            module_version=self.configuration.module_version,
            state=state,
            phase=phase,
            sequence=sequence,
            occurred_at=datetime.now(timezone.utc),
            result_id=result.data_id if result else None,
            result_message_id=result.message_id if result else None,
            error_type=type(error).__name__ if error else None,
            error_message=str(error) if error else None,
        )
        content = asdict(event)
        content["occurred_at"] = event.occurred_at.isoformat()
        data = Data(
            meta=Metadata(
                id=uuid4().hex, kind="event", schema="ComputationState", version="1.0.0",
                content_type="application/json", encoding="utf-8",
            ),
            content=json.dumps(content, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        )
        return await self.output(target, self._request(target, req, data, "computation.state"), data)

    async def _failure(
        self, target: str, req: Request,
        phase: Literal["input", "process", "output"], sequence: int, error: Exception,
    ) -> None:
        try:
            await self._state(target, req, "failed", phase, sequence, error=error)
        except Exception as reporting_error:
            error.add_note(f"Failure state could not be delivered: {reporting_error}")

    async def run(self, localWorkerId: str, targetWorkerId: str, rules: RulesT) -> Data:
        """Consume and process one request, then publish result before completion.

        Transport failures propagate. A failure sending completion after the
        result was queued is not relabeled as a calculation failure. Cancellation
        propagates without falsely announcing completion or auto-resubmitting.
        """
        try:
            delivery, value = await self.input(localWorkerId)
        except InputError as exc:
            await self._failure(targetWorkerId, exc.delivery.request, "input", 1, exc.cause)
            raise
        req = delivery.request
        await self._state(targetWorkerId, req, "running", "process", 1)
        try:
            result = await self.process(value, rules)
        except Exception as exc:
            await self._failure(targetWorkerId, req, "process", 2, exc)
            raise
        try:
            meta = Metadata(
                id=uuid4().hex, kind="result", schema=self.configuration.output_schema,
                version=self.configuration.output_version,
                content_type=self.configuration.output_content_type,
            )
            data = await _invoke(self.codec.encode, result, meta)
            if not isinstance(data, Data) or not isinstance(data.meta, Metadata):
                raise TypeError("Codec must return a Data envelope with Metadata.")
            for field in ("id", "kind", "schema", "version", "content_type"):
                if getattr(data.meta, field) != getattr(meta, field):
                    raise ValueError(f"Codec changed required output metadata: {field}.")
            receipt = await self.output(
                targetWorkerId, self._request(targetWorkerId, req, data, "computation.result"), data,
            )
        except Exception as exc:
            await self._failure(targetWorkerId, req, "output", 2, exc)
            raise
        await self._state(targetWorkerId, req, "completed", "output", 2, result=receipt)
        return data
