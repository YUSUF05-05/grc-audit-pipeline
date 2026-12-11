"""Local lazy worker supervision; bindings/tracking are in-memory, not durable."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable

from arch.backend.orchestrator import units, validation
from arch.interfaces.runner import RunnerInterface
from arch.interfaces.worker import WorkerInterface
from arch.models.supervisor.attempt import Attempt
from arch.models.supervisor.binding import Binding
from arch.models.supervisor.error import SupervisorError
from arch.models.supervisor.registration import Registration
from arch.models.supervisor.state import WorkerState
from arch.models.supervisor.status import WorkerStatus


class Supervisor:
    """One event-loop-local consumer per registered unit; no whole-worker Stop.

    Unbound deliveries are retained in memory with backpressure until bind/stop.
    Production must prebind before destructive receive or add durable staging.
    This class supplies neither distributed ownership nor process-loss recovery.
    """
    def __init__(self):
        self._units, self._instances = {}, set()
        self._closing = False

    @staticmethod
    def _snapshot(entry):
        return WorkerStatus(entry["registration"].computation.worker_id, entry["state"],
                            entry["instance"], entry["active"], entry["error"])

    @staticmethod
    def _fail(entry, code, message):
        entry["state"], entry["error"] = WorkerState.FAILED, SupervisorError(code, message)
        return entry["error"]

    def _lookup(self, worker_id):
        try:
            validation.text(worker_id, "worker_id")
        except (TypeError, ValueError) as exc:
            return SupervisorError("worker.invalid", str(exc))
        return self._units.get(worker_id)

    async def register(self, registration: Registration, communication: WorkerInterface,
                       factory: Callable[[], RunnerInterface | Awaitable[RunnerInterface]]) -> Registration | SupervisorError:
        if self._closing:
            return SupervisorError("supervisor.closed", "Supervisor is closing or closed.")
        try:
            units.registration(registration)
            if not isinstance(communication, WorkerInterface) or not callable(factory):
                raise ValueError("Registration requires communication and a runner factory.")
            if communication.worker.id != registration.computation.worker_id:
                raise ValueError("Communication and computation worker IDs differ.")
            validation.text(communication.worker.stream.id, "stream_id")
        except (TypeError, ValueError) as exc:
            return SupervisorError("registration.invalid", str(exc))
        worker_id = registration.computation.worker_id
        old = self._units.get(worker_id)
        if old is not None:
            if old["registration"] == registration and old["communication"] is communication and old["factory"] is factory:
                return old["registration"]
            return SupervisorError("registration.conflict", "Worker identity already has different dependencies/contracts.")
        if any(entry["communication"].worker.stream.id == communication.worker.stream.id for entry in self._units.values()):
            return SupervisorError("stream.conflict", "Stream is already assigned to another computation worker.")
        self._units[worker_id] = {
            "registration": registration, "communication": communication, "factory": factory,
            "runner": None, "start": None, "consumer": None, "run": None,
            "instance": None, "active": None, "pending": None, "error": None,
            "state": WorkerState.REGISTERED, "bindings": {}, "attempts": {},
            "stops": set(), "changed": asyncio.Event(),
        }
        return registration

    async def bind(self, binding: Binding) -> Binding | SupervisorError:
        if self._closing:
            return SupervisorError("supervisor.closed", "Supervisor is closing or closed.")
        if not isinstance(binding, Binding):
            return SupervisorError("binding.invalid", "bind requires a Binding.")
        worker_id = getattr(binding.request, "target_id", None)
        entry = self._lookup(worker_id)
        if not isinstance(entry, dict):
            return entry or SupervisorError("worker.unknown", "Binding target is not registered.")
        try:
            units.binding(binding, entry["registration"])
        except (TypeError, ValueError) as exc:
            return SupervisorError("binding.invalid", str(exc))
        message = binding.request.message_id
        previous = entry["bindings"].get(message)
        if previous is not None:
            if previous == binding:
                return previous
            return SupervisorError("binding.conflict", "Delivery identity already has different rules/header/context.")
        entry["bindings"][message] = binding
        if message not in entry["attempts"]:
            entry["attempts"][message] = Attempt(worker_id, message, "waiting", instance_id=entry["instance"])
        entry["changed"].set()
        return binding

    async def ensure(self, workerId: str) -> WorkerStatus | SupervisorError:
        if self._closing:
            return SupervisorError("supervisor.closed", "Supervisor is closing or closed.")
        entry = self._lookup(workerId)
        if not isinstance(entry, dict):
            return entry or SupervisorError("worker.unknown", "Worker is not registered.")
        if entry["state"] is WorkerState.FAILED:
            return entry["error"] or SupervisorError("worker.failed", "Failed worker cannot be restarted without resolving its old instance.")
        if entry["start"] is None:
            entry["state"] = WorkerState.STARTING
            entry["start"] = asyncio.create_task(self._start(entry))
        await asyncio.shield(entry["start"])
        return entry["error"] if entry["state"] is WorkerState.FAILED else self._snapshot(entry)

    async def _start(self, entry):
        try:
            runner = entry["factory"]()
            if inspect.isawaitable(runner):
                runner = await runner
            if not isinstance(runner, RunnerInterface) or runner.registration != entry["registration"]:
                raise ValueError("Runner does not match its registered lifecycle contract.")
            validation.text(runner.instance_id, "instance_id")
            if runner.instance_id in self._instances:
                raise ValueError("Runner instance identity has already been used.")
            self._instances.add(runner.instance_id)
            entry["runner"], entry["instance"] = runner, runner.instance_id
            entry["state"] = WorkerState.STOPPED if self._closing else WorkerState.IDLE
            if not self._closing:
                entry["consumer"] = asyncio.create_task(self._consume(entry))
        except asyncio.CancelledError:
            self._fail(entry, "startup.interrupted", "Startup was interrupted; no replacement instance was created.")
            raise
        except Exception as exc:
            self._fail(entry, "startup.failed", f"Runner startup failed: {type(exc).__name__}: {exc}")

    async def _run(self, entry, delivery, binding):
        message, worker_id = delivery.request.message_id, entry["registration"].computation.worker_id
        if message in entry["stops"]:
            return Attempt(worker_id, message, "cancelled", True, entry["instance"])
        # Runner acceptance/tracking precedes its first suspension by contract.
        return await entry["runner"].run(delivery, binding)

    async def _consume(self, entry):
        worker_id = entry["registration"].computation.worker_id
        try:
            while not self._closing:
                entry["state"], entry["active"] = WorkerState.IDLE, None
                delivery = await entry["communication"].recv(worker_id)
                entry["pending"] = delivery
                units.delivery(delivery, entry["registration"])
                message = delivery.request.message_id
                old = entry["attempts"].get(message)
                if old is not None and old.quiescent:
                    entry["pending"] = None
                    continue
                entry["state"], entry["active"] = WorkerState.BUSY, message
                entry["attempts"][message] = Attempt(worker_id, message, "waiting", instance_id=entry["instance"])
                while message not in entry["bindings"] and message not in entry["stops"] and not self._closing:
                    entry["changed"].clear()
                    await entry["changed"].wait()
                if message in entry["stops"] or self._closing:
                    entry["attempts"][message] = Attempt(worker_id, message, "cancelled", True, entry["instance"])
                    entry["pending"] = None
                    continue
                binding = entry["bindings"][message]
                units.delivery(delivery, entry["registration"], binding)
                entry["attempts"][message] = Attempt(worker_id, message, "running", instance_id=entry["instance"])
                entry["run"] = asyncio.create_task(self._run(entry, delivery, binding))
                report = await asyncio.shield(entry["run"])
                units.attempt(report, worker_id, message, entry["instance"])
                entry["attempts"][message] = report
                if not report.quiescent:
                    self._fail(entry, "runner.unsettled", "Runner returned while its attempt may still be active.")
                    return
                entry["run"], entry["pending"] = None, None
        except asyncio.CancelledError:
            if not self._closing:
                self._fail(entry, "consumer.interrupted", "Consumer stopped; underlying attempt tracking was retained.")
                if entry["run"] is not None and entry["active"] is not None:
                    await asyncio.shield(entry["runner"].cancel(entry["active"]))
            raise
        except Exception as exc:
            self._fail(entry, "consumer.failed", f"Consumer failed: {type(exc).__name__}: {exc}")

    async def stop(self, workerId: str, messageId: str) -> Attempt | SupervisorError:
        entry = self._lookup(workerId)
        if not isinstance(entry, dict):
            return entry or SupervisorError("worker.unknown", "Worker is not registered.")
        try:
            validation.text(messageId, "message_id")
        except (TypeError, ValueError) as exc:
            return SupervisorError("attempt.invalid", str(exc))
        known = entry["attempts"].get(messageId)
        if known is None:
            return Attempt(workerId, messageId, "unknown", instance_id=entry["instance"])
        if known.quiescent:
            return known
        entry["stops"].add(messageId)
        entry["changed"].set()
        if entry["active"] == messageId and entry["run"] is not None:
            try:
                report = await entry["runner"].cancel(messageId)
                units.attempt(report, workerId, messageId, entry["instance"])
                entry["attempts"][messageId] = report
                return report
            except Exception as exc:
                return SupervisorError("stop.uncertain", f"Runner cancellation failed: {type(exc).__name__}: {exc}", True)
        report = Attempt(workerId, messageId, "cancelled", True, entry["instance"])
        entry["attempts"][messageId] = report
        return report

    async def status(self, workerId: str) -> WorkerStatus | SupervisorError | None:
        entry = self._lookup(workerId)
        return self._snapshot(entry) if isinstance(entry, dict) else entry

    async def attempt(self, workerId: str, messageId: str) -> Attempt | SupervisorError | None:
        entry = self._lookup(workerId)
        if not isinstance(entry, dict):
            return entry
        try:
            validation.text(messageId, "message_id")
            if entry["runner"] is not None and entry["active"] == messageId and entry["run"] is not None:
                report = await entry["runner"].inspect(messageId)
                if report is not None:
                    units.attempt(report, workerId, messageId, entry["instance"])
                    entry["attempts"][messageId] = report
            return entry["attempts"].get(messageId)
        except Exception as exc:
            return SupervisorError("attempt.uncertain", f"Cannot inspect attempt: {type(exc).__name__}: {exc}", True)

    async def close(self) -> tuple[WorkerStatus, ...] | SupervisorError:
        """Application shutdown: gate queued work, join active work, then close loops.

        This additional lifecycle helper is not per-attempt Stop and may wait for
        synchronous hooks to return. Do not replace it with cancelling all tasks.
        """
        self._closing = True
        for entry in self._units.values():
            if entry["start"] is not None:
                await asyncio.shield(entry["start"])
            for message, report in tuple(entry["attempts"].items()):
                if not report.quiescent:
                    result = await self.stop(entry["registration"].computation.worker_id, message)
                    if isinstance(result, SupervisorError):
                        return result
            if entry["run"] is not None:
                try:
                    report = await asyncio.shield(entry["run"])
                    units.attempt(report, entry["registration"].computation.worker_id, entry["active"], entry["instance"])
                    if not report.quiescent:
                        return SupervisorError("shutdown.unsettled", "Attempt is not quiescent.")
                    entry["attempts"][report.message_id] = report
                except Exception as exc:
                    return SupervisorError("shutdown.uncertain", f"Cannot join active attempt: {type(exc).__name__}: {exc}")
            consumer = entry["consumer"]
            if consumer is not None:
                consumer.cancel()
                await asyncio.gather(consumer, return_exceptions=True)
            entry["state"], entry["active"], entry["pending"], entry["run"] = WorkerState.STOPPED, None, None, None
        return tuple(self._snapshot(entry) for entry in self._units.values())
