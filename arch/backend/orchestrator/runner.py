"""Attempt-scoped adapter around existing ComputationWorker lifecycle hooks."""

from __future__ import annotations

import asyncio
import inspect
from uuid import uuid4

from arch.backend.orchestrator import units
from arch.backend.worker.computation import ComputationWorker
from arch.models.orchestrator.error import CoreError
from arch.models.message.delivery import Delivery
from arch.models.supervisor.attempt import Attempt
from arch.models.supervisor.binding import Binding
from arch.models.supervisor.error import SupervisorError
from arch.models.supervisor.registration import Registration


class _Hooks:
    """Own synchronous hook tasks; cancellation never cancels their thread waiters."""
    def __init__(self):
        self.stopping = False
        self.threads, self.awaitables = set(), set()

    async def invoke(self, function, *args):
        if self.stopping:
            raise asyncio.CancelledError
        work = asyncio.create_task(asyncio.to_thread(function, *args))
        self.threads.add(work)
        work.add_done_callback(self.threads.discard)
        value = await asyncio.shield(work)
        if inspect.isawaitable(value):
            work = asyncio.ensure_future(value)
            self.awaitables.add(work)
            work.add_done_callback(self.awaitables.discard)
            if self.stopping:
                work.cancel()
            value = await asyncio.shield(work)
        if self.stopping:
            raise asyncio.CancelledError
        return value

    def cancel(self):
        self.stopping = True
        for task in tuple(self.awaitables):
            task.cancel()

    async def drain(self):
        while self.threads or self.awaitables:
            await asyncio.gather(*(asyncio.shield(task) for task in (*self.threads, *self.awaitables)), return_exceptions=True)


class _Processor:
    def __init__(self, original, hooks):
        self.original, self.hooks = original, hooks

    async def process(self, value, rules):
        return await self.hooks.invoke(self.original.process, value, rules)


class _Codec:
    def __init__(self, original, hooks):
        self.original, self.hooks = original, hooks

    async def decode(self, data, expected):
        return await self.hooks.invoke(self.original.decode, data, expected)

    async def encode(self, value, metadata):
        return await self.hooks.invoke(self.original.encode, value, metadata)


class _Communication:
    """One local delivery plus guarded sends; shared input is never read again."""
    def __init__(self, original, delivery, registration, hooks):
        self.original, self.delivery, self.registration, self.hooks = original, delivery, registration, hooks
        self.worker, self.used = original.worker, False

    async def recv(self, workerId):
        if self.hooks.stopping:
            raise asyncio.CancelledError
        if workerId != self.worker.id or self.used:
            raise RuntimeError("Attempt communication can consume its supplied delivery once.")
        self.used = True
        return self.delivery

    async def send(self, workerId, request, data):
        if self.hooks.stopping:
            raise asyncio.CancelledError
        source = self.delivery.request
        if (workerId, request.target_id, request.sender_id, request.correlation_id, request.parent_id) != (
            self.registration.reply_worker_id, self.registration.reply_worker_id, self.worker.id,
            source.correlation_id, source.message_id,
        ):
            raise ValueError("Attempt output changed its reply route or correlation.")
        return await self.original.send(workerId, request, data)

    async def transfer(self, workerId, request, data):
        raise RuntimeError("Computation runners never transfer or route workflow data.")


class ComputationRunner:
    """Local runner instance; unit-owned async hooks must clean up their own work.

    Top-level sync hooks stay shielded/tracked until their actual calls return.
    Async hooks are cooperatively cancelled and awaited through their cleanup.
    Detached work hidden inside a hook remains that unit's responsibility.
    """
    def __init__(self, registration: Registration, unit: ComputationWorker):
        units.registration(registration)
        if not isinstance(unit, ComputationWorker) or unit.configuration != registration.computation:
            raise ValueError("Runner unit configuration must match its registration.")
        self.registration, self.unit = registration, unit
        self.instance_id = uuid4().hex
        self._jobs, self._reports = {}, {}

    async def run(self, delivery: Delivery, binding: Binding) -> Attempt:
        worker_id = self.registration.computation.worker_id
        try:
            units.delivery(delivery, self.registration, binding)
        except (TypeError, ValueError) as exc:
            message = getattr(getattr(delivery, "request", None), "message_id", "invalid")
            return Attempt(worker_id, message, "unknown", instance_id=self.instance_id,
                           error=SupervisorError("delivery.invalid", str(exc)))
        message = delivery.request.message_id
        old = self._jobs.get(message)
        if old is not None:
            if (old["delivery"], old["binding"]) != (delivery, binding):
                return Attempt(worker_id, message, "unknown", instance_id=self.instance_id,
                               error=SupervisorError("attempt.conflict", "Delivery identity already has different input/rules."))
            return await asyncio.shield(old["task"])
        hooks = _Hooks()
        job = {"delivery": delivery, "binding": binding, "hooks": hooks}
        self._jobs[message] = job
        self._reports[message] = Attempt(worker_id, message, "running", instance_id=self.instance_id)
        job["task"] = asyncio.create_task(self._execute(job))
        # Cancelling the consumer/waiter cannot erase knowledge of running threads.
        return await asyncio.shield(job["task"])

    async def _execute(self, job):
        delivery, binding, hooks = job["delivery"], job["binding"], job["hooks"]
        worker_id, message = self.registration.computation.worker_id, delivery.request.message_id
        communication = _Communication(self.unit.communication, delivery, self.registration, hooks)
        codec = _Codec(self.unit.codec, hooks)
        unit = ComputationWorker(self.unit.configuration, communication, _Processor(self.unit.processor, hooks), codec,
                                 input_type=self.unit.input_type, rules_type=self.unit.rules_type, output_type=self.unit.output_type)
        state, error = "completed", None
        try:
            try:
                rules = await codec.decode(binding.rules, self.unit.rules_type)
                if not isinstance(rules, self.unit.rules_type):
                    raise TypeError("Decoded rules do not match the unit's rules type.")
            except Exception as exc:
                await unit._failure(self.registration.reply_worker_id, delivery.request, "input", 1, exc)
                raise
            await unit.run(worker_id, self.registration.reply_worker_id, rules)
        except asyncio.CancelledError:
            if hooks.stopping:
                state = "cancelled"
            else:
                state, error = "failed", SupervisorError("runner.interrupted", "Attempt stopped without a supervisor cancellation request.")
        except Exception as exc:
            state, error = "failed", CoreError(type(exc).__name__, str(exc))
        finally:
            # Even an unexpectedly cancelled pipeline cannot outrun tracked hooks.
            await hooks.drain()
        if hooks.stopping:
            state, error = "cancelled", None
        report = Attempt(worker_id, message, state, True, self.instance_id, error)
        self._reports[message] = report
        return report

    async def cancel(self, messageId: str) -> Attempt:
        worker_id = self.registration.computation.worker_id
        report = self._reports.get(messageId)
        if report is None:
            return Attempt(worker_id, messageId, "unknown", instance_id=self.instance_id)
        if report.quiescent:
            return report
        self._jobs[messageId]["hooks"].cancel()
        report = Attempt(worker_id, messageId, "cancelling", instance_id=self.instance_id)
        self._reports[messageId] = report
        return report

    async def inspect(self, messageId: str) -> Attempt | None:
        return self._reports.get(messageId)
