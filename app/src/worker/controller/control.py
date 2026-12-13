"""Handle a worker's inbox, thread handoff, progress, and replies."""

from concurrent.futures import Future
from threading import Condition
from typing import Literal
from uuid import uuid4

from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import RequestQueue
from model.src.stream import Data, JSONValue, Request


Phase = Literal["accepting", "processing", "submitting"]


class Control:
    def __init__(
        self, inbox: RequestQueue, worker_name: str, worker_type: str,
        transmit: Transmit, orchestrator: RequestQueue,
    ) -> None:
        self._inbox = inbox
        self._name = worker_name
        self._type = worker_type
        self._transmit = transmit
        self._orchestrator = orchestrator
        self._ready = Condition()
        self._work: tuple[Request, Future[JSONValue]] | None = None
        self._phase: tuple[str, Phase] | None = None
        self._closed = False

    def submit(self, request: Request) -> Request:
        if request.kind != "request" or request.dest != self._name:
            return Request(
                request.request_id, request.job_id, self._name, request.src,
                kind="error", code="invalid_request", message="Request does not belong to this worker.",
            )
        self._inbox.send(request)
        return Request(request.request_id, request.job_id, self._name, request.src, kind="accepted")

    def state(self, request_id: str, phase: Phase) -> None:
        with self._ready:
            self._phase = (request_id, phase)
            self._ready.notify_all()

    def take(self) -> tuple[Request, Future[JSONValue]] | None:
        """Wait for Control to hand a request to the Computation thread."""
        with self._ready:
            self._ready.wait_for(lambda: self._work is not None or self._closed)
            work = self._work
            self._work = None
            return work

    def close(self) -> None:
        """Release the Computation thread when the Control loop exits."""
        with self._ready:
            self._closed = True
            self._ready.notify_all()

    def run(self) -> None:
        while True:
            request = self._inbox.recv()
            if request.kind == "shutdown" and (request.src, request.dest) == ("orchestrator", self._name):
                return
            self._publish_phase(request, "accepting")
            outcome: Future[JSONValue] = Future()
            with self._ready:
                self._work = (request, outcome)
                self._ready.notify_all()
                self._ready.wait_for(lambda: self._phase is not None)
                assert self._phase is not None
                request_id, phase = self._phase
                self._phase = None
            assert request_id == request.request_id
            self._publish_phase(request, phase)
            self._publish_reply(request, outcome)

    def _publish_phase(self, request: Request, phase: Phase) -> None:
        self._transmit.send(self._orchestrator, Request(
            request.request_id, request.job_id, self._name, "orchestrator",
            kind="progress", step=request.step, phase=phase, worker_type=self._type,
        ))

    def _publish_reply(self, request: Request, outcome: Future[JSONValue]) -> None:
        data = None
        try:
            payload = outcome.result()
        except Exception:
            reply = Request(
                request.request_id, request.job_id, self._name, "orchestrator",
                kind="error", step=request.step, code="operation_failed",
                message="The worker could not complete the operation.",
            )
        else:
            if payload is not None:
                data = Data(uuid4().hex, self._name, "orchestrator", payload)
            reply = Request(
                request.request_id, request.job_id, self._name, "orchestrator", kind="result",
                step=request.step, data_id=data.data_id if data is not None else None,
            )
        self._publish_phase(request, "submitting")
        self._transmit.send(self._orchestrator, reply, data)
