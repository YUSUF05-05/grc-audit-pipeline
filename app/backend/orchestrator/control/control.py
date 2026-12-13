"""Accept and route requests through the orchestrator's main queue."""

from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import replace
from logging import getLogger
from threading import Lock
from typing import TypeVar
from uuid import uuid4

from interface.backend.orchestrator.api import API
from interface.backend.orchestrator.core import Core
from interface.backend.orchestrator.event import Event
from interface.backend.orchestrator.supervisor import Supervisor
from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue
from model.backend.orchestrator.core import State
from model.src.stream import Data, JSONValue, Request


logger = getLogger(__name__)
Result = TypeVar("Result")


class Control:
    def __init__(
        self,
        queue: RequestQueue,
        transmit: Transmit,
        *,
        supervisor: Supervisor,
        inboxes: Mapping[str, RequestQueue] | None = None,
        core: Core | None = None,
        pool: DataPool | None = None,
        event: Event | None = None,
        api: API | None = None,
        routes: Mapping[str, str] | None = None,
        database: str | None = None,
        callers: Mapping[str, RequestQueue] | None = None,
    ) -> None:
        self._queue = queue
        self._transmit = transmit
        self._supervisor = supervisor
        self._inboxes = {} if inboxes is None else inboxes
        self._core = core
        self._pool = pool
        self._event = event
        self._api = api
        self._routes = {} if routes is None else dict(routes)
        self._database = database
        self._callers = {} if callers is None else callers
        self._threads: dict[str, ThreadPoolExecutor] = {}
        self._pending: dict[tuple[str, str], tuple[Request, Request, dict[str, JSONValue]]] = {}
        self._writes: set[tuple[str, str]] = set()
        self._admission = Lock()
        self._admitted: set[Request] = set()
        self._draining = False

    def submit(self, request: Request, payload: JSONValue = None) -> Request:
        """Submit from a caller already in the orchestrator process."""
        with self._admission:
            acceptance, request = self._prepare(request)
            if acceptance.kind == "error":
                return acceptance

            data = None
            if payload is not None:
                data_id = request.data_id or uuid4().hex
                request = replace(request, data_id=data_id)
                data = Data(data_id, request.src, request.dest, payload)

            try:
                self._send(self._queue, request, data)
            except Exception:
                return replace(
                    acceptance, kind="error", code="submission_failed",
                    message="Could not queue the request.",
                )

            self._admitted.add(request)
            return acceptance

    def _prepare(self, request: Request) -> tuple[Request, Request]:
        acceptance = Request(
            request_id=request.request_id,
            job_id=request.job_id,
            src="orchestrator",
            dest=request.src,
            kind="accepted",
        )
        if request.kind != "request":
            return replace(
                acceptance, kind="error", code="invalid_request",
                message="Only request messages can be submitted.",
            ), request
        if self._draining:
            return replace(
                acceptance, kind="error", code="shutting_down",
                message="The orchestrator is shutting down.",
            ), request

        if request.dest == "orchestrator":
            destination = self._routes.get(request.operation) if request.operation is not None else None
            if destination is None:
                return replace(
                    acceptance, kind="error", code="unsupported_operation",
                    message="Unknown job operation.",
                ), request
            if destination not in self._inboxes:
                return replace(
                    acceptance, kind="error", code="submission_failed",
                    message="No worker is available for this operation.",
                ), request
            request = replace(request, dest=destination, step=request.step or request.operation)

        return acceptance, request

    def run(self) -> None:
        """Start the component threads, then route messages from the main queue."""
        with ExitStack() as stack:
            self._threads = {
                name: stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix=name))
                for name in ("API", "Core", "Event", "Supervisor", "Transmit")
            }
            try:
                # Executors create their threads on the first submission. Wait for
                # each to start before Control begins reading the request queue.
                for thread in self._threads.values():
                    thread.submit(lambda: None).result()
                while not self._draining or self._admitted or self._pending or self._writes:
                    self.handle(self._queue.recv())
                self._call("Supervisor", self._supervisor.stop)
            finally:
                self._threads = {}

    def _call(self, component: str, function: Callable[..., Result], *args: object) -> Result:
        thread = self._threads.get(component)
        if thread is None:
            return function(*args)
        return thread.submit(function, *args).result()

    def _send(self, queue: RequestQueue, message: Request, data: Data | None = None) -> None:
        self._call("Transmit", self._transmit.send, queue, message, data)

    def handle(self, message: Request) -> None:
        """Route queue messages and close admission when shutdown is requested."""
        if message.kind == "shutdown" and (message.src, message.dest) == ("orchestrator", "orchestrator"):
            with self._admission:
                self._draining = True
        elif message.kind == "request":
            with self._admission:
                admitted = message in self._admitted
                self._admitted.discard(message)
            caller = self._callers.get(message.src)
            if not admitted and caller is not None:
                self._accept_remote(message, caller)
            elif admitted or not self._draining:
                self._route(message)
        elif message.kind == "progress":
            pending = self._matching_request(message)
            if self._event is not None and pending is not None and pending[1].dest != "api":
                self._record(message)
        elif message.kind in ("result", "error"):
            self._complete(message)
        else:
            raise ValueError(f"Control cannot handle {message.kind!r} messages.")

    def _accept_remote(self, message: Request, caller: RequestQueue) -> None:
        acceptance, request = self._prepare(message)
        data = None
        if acceptance.kind == "accepted" and message.data_id is not None:
            try:
                request, data = self._readdress(message, request)
            except (KeyError, ValueError):
                acceptance = replace(acceptance, kind="error", code="invalid_request", message="Invalid job payload.")

        self._send(caller, acceptance)
        if acceptance.kind == "accepted":
            try:
                self._route(request, data)
            except Exception:
                logger.exception("Could not dispatch request %s", message.request_id)
                failure = replace(acceptance, kind="error", code="dispatch_failed", message="Could not dispatch the request.")
                self._send(caller, failure)

    def _route(self, message: Request, data: Data | None = None) -> None:
        if message.dest != "api" or self._api is None:
            self._dispatch(message, data)
            return

        reply = self._call("API", self._api.handle, message)
        if reply.kind == "request" and self._database is not None:
            query = replace(reply, request_id=uuid4().hex, dest=self._database)
            self._dispatch(query, original=message)
        else:
            if reply.kind == "request":
                reply = replace(
                    reply, dest=message.src, kind="error", code="database_unavailable",
                    message="No database worker is configured.",
                )
            self._send(self._inbox(reply.dest), reply)

    def _inbox(self, destination: str) -> RequestQueue:
        inbox = self._callers.get(destination)
        if inbox is None:
            inbox = self._inboxes.get(destination)
        if inbox is None:
            raise ValueError(f"No inbox registered for destination {destination!r}.")
        return inbox

    def _dispatch(
        self, message: Request, data: Data | None = None, *,
        original: Request | None = None, track: bool = True,
        history: dict[str, JSONValue] | None = None,
    ) -> None:
        self._send(self._inbox(message.dest), message, data)
        self._call("Supervisor", self._supervisor.ensure, message.dest)
        key = (message.job_id, message.request_id)
        if track:
            self._pending[key] = (
                message, message if original is None else original, {} if history is None else history,
            )
        else:
            self._writes.add(key)

    def _matching_request(self, message: Request) -> tuple[Request, Request, dict[str, JSONValue]] | None:
        pending = self._pending.get((message.job_id, message.request_id))
        if pending is None or message.src != pending[0].dest or message.dest != "orchestrator":
            return None
        return pending

    def _complete(self, result: Request) -> None:
        pending = self._matching_request(result)
        if pending is None:
            if result.src == self._database and result.dest == "orchestrator":
                self._writes.discard((result.job_id, result.request_id))
                if result.kind == "error":
                    logger.error("Database operation failed for job %s: %s", result.job_id, result.message)
            return
        previous, original, history = pending

        del self._pending[result.job_id, result.request_id]
        step = previous.step or previous.operation
        try:
            if result.kind == "result" and self._core is not None and original.dest != "api" and step is not None:
                state = State(previous.job_id, step, previous.request_id, original.operation)
                decision = self._call("Core", self._core.decide, state, result)
                if decision.operation is not None and decision.dest is not None:
                    history[step] = self._payload(result)
                    payload = self._call("Core", self._core.prepare, state, history)
                    data_id = uuid4().hex if payload is not None else None
                    next_request = Request(
                        uuid4().hex, result.job_id, "orchestrator", decision.dest,
                        step=decision.operation, operation=decision.operation, action="process", data_id=data_id,
                    )
                    data = Data(data_id, next_request.src, next_request.dest, payload) if data_id else None
                    self._dispatch(next_request, data, original=original, history=history)
                    return
            reply = replace(result, request_id=original.request_id, src="orchestrator", dest=original.src)
            reply, data = self._readdress(result, reply)
        except Exception:
            logger.exception("Could not advance job %s", result.job_id)
            reply = Request(
                original.request_id, original.job_id, "orchestrator", original.src,
                kind="error", step=step, code="workflow_failed", message="Could not advance the job.",
            )
            data = None
        if original.dest != "api":
            self._record(reply, None if data is None else data.payload)
        self._send(self._inbox(reply.dest), reply, data)

    def _record(self, message: Request, payload: JSONValue = None) -> None:
        if self._database is None or self._event is None:
            return
        operation, fields = self._call("Event", self._event.handle, message, payload)
        data = Data(uuid4().hex, "orchestrator", self._database, fields)
        request = Request(
            uuid4().hex, message.job_id, data.src, data.dest, operation=operation,
            action="process", data_id=data.data_id,
        )
        self._dispatch(request, data, track=False)

    def _readdress(self, result: Request, message: Request) -> tuple[Request, Data | None]:
        if result.data_id is None:
            return message, None
        data = Data(uuid4().hex, message.src, message.dest, self._payload(result))
        return replace(message, data_id=data.data_id), data

    def _payload(self, result: Request) -> JSONValue:
        if result.data_id is None:
            return None
        if self._pool is None:
            raise ValueError("Workflow result routing requires a data pool.")

        entry = self._pool.get(result.data_id)
        if (entry.data_id, entry.src, entry.dest) != (result.data_id, result.src, result.dest):
            raise ValueError("Stored payload does not match the result.")

        return entry.payload
