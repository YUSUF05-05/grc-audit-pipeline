"""Submit frontend requests and match replies from the orchestrator."""

from concurrent.futures import Future
from dataclasses import replace
from threading import Lock
from uuid import uuid4

from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue
from model.src.stream import Data, JSONValue, Request


Pending = tuple[Request, JSONValue, Future[Request], Future[Request]]
Prepared = tuple[Request, Data | None]
Delivery = tuple[Request, Future[Request], Future[Request]]


def _rejection(request: Request, code: str, message: str) -> Request:
    return Request(
        request.request_id, request.job_id, "orchestrator", request.src,
        kind="error", code=code, message=message,
    )


class Handler:
    def __init__(self, requests: RequestQueue, inbox: RequestQueue, *, pool: DataPool, transmit: Transmit) -> None:
        self._requests = requests
        self._inbox = inbox
        self._pool = pool
        self._transmit = transmit
        self._lock = Lock()
        self._pending: dict[str, Pending] = {}
        self._closed = False

    def submit(self, request: Request, payload: JSONValue = None) -> tuple[Request, Future[Request]]:
        """Return the acceptance and a future for this request's final reply."""
        result: Future[Request] = Future()
        if request.kind != "request":
            rejected = _rejection(request, "invalid_request", "Only request messages can be submitted.")
            result.set_result(rejected)
            return rejected, result

        acknowledgment: Future[Request] = Future()
        pending = (request, payload, acknowledgment, result)
        with self._lock:
            if self._closed:
                rejected = _rejection(request, "shutting_down", "The frontend is shutting down.")
                result.set_result(rejected)
                return rejected, result
            if request.request_id in self._pending:
                raise ValueError(f"Request {request.request_id!r} is already pending.")
            self._pending[request.request_id] = pending

        try:
            self._inbox.send(request)
        except Exception:
            with self._lock:
                if self._pending.get(request.request_id) is pending:
                    del self._pending[request.request_id]
            rejected = _rejection(request, "submission_failed", "Could not queue the request.")
            result.set_result(rejected)
            return rejected, result

        return acknowledgment.result(), result

    def input(self, request: Request, payload: JSONValue) -> Prepared:
        """Prepare any outgoing payload for the addressed request."""
        if request.kind != "request" or payload is None:
            return request, None
        data_id = request.data_id or uuid4().hex
        return replace(request, data_id=data_id), Data(data_id, request.src, request.dest, payload)

    def process(self, prepared_input: Prepared, rules: None = None) -> Delivery | None:
        """Forward a submission or match an orchestrator reply to its caller."""
        message, data = prepared_input
        if message.kind == "request":
            try:
                self._transmit.send(self._requests, message, data)
            except Exception:
                message = _rejection(message, "submission_failed", "Could not queue the request.")
            else:
                return None

        if message.kind not in ("accepted", "result", "error") or message.src != "orchestrator":
            return None

        with self._lock:
            pending = self._pending.get(message.request_id)
            if pending is None:
                return None
            request, _, acknowledgment, result = pending
            if (message.job_id, message.dest) != (request.job_id, request.src):
                return None
            if message.kind != "accepted":
                del self._pending[message.request_id]
        return message, acknowledgment, result

    def output(self, result: Delivery | None) -> None:
        """Deliver the acceptance or outcome to the waiting HTTP request."""
        if result is None:
            return
        reply, acknowledgment, outcome = result
        if reply.kind != "accepted" and outcome.set_running_or_notify_cancel():
            outcome.set_result(reply)
        if not acknowledgment.done():
            acknowledgment.set_result(reply)

    def read(self, reply: Request) -> JSONValue:
        """Read the payload addressed to Handler for a reply."""
        if reply.data_id is None:
            return None
        data = self._pool.get(reply.data_id)
        if (data.data_id, data.src, data.dest) != (reply.data_id, reply.src, reply.dest):
            raise ValueError("Stored payload does not match the reply.")
        return data.payload

    def run(self) -> None:
        """Handle local submissions and orchestrator replies on the Handler thread."""
        while True:
            message = self._inbox.recv()
            if message.kind == "shutdown" and (message.src, message.dest) == ("handler", "handler"):
                with self._lock:
                    pending = list(self._pending.values())
                    self._pending.clear()
                for request, _, acknowledgment, outcome in pending:
                    reply = _rejection(request, "shutting_down", "The frontend is shutting down.")
                    self.output((reply, acknowledgment, outcome))
                return
            payload = None
            if message.kind == "request":
                with self._lock:
                    pending = self._pending.get(message.request_id)
                    if pending is None or pending[0] != message:
                        continue
                    request, payload, acknowledgment, result = pending
                    self._pending[message.request_id] = (request, None, acknowledgment, result)
            self.output(self.process(self.input(message, payload)))

    def stop(self) -> None:
        """Release the listener and resolve any waiting frontend calls."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        self._inbox.send(Request("shutdown", "", "handler", "handler", kind="shutdown"))
