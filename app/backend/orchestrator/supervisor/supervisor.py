"""Register workers and start them with their assigned inboxes."""

from collections.abc import Callable, Mapping
from multiprocessing.process import BaseProcess
from types import MappingProxyType

from app.src.stream import RequestQueue
from model.src.stream import Request
from model.src.worker import Registration


class Supervisor:
    def __init__(
        self, starters: Mapping[str, Callable[[RequestQueue], BaseProcess]] | None = None,
    ) -> None:
        self._workers: dict[str, Registration] = {}
        self._inboxes: dict[str, RequestQueue] = {}
        self._starters = {} if starters is None else dict(starters)
        self._processes: dict[str, BaseProcess] = {}
        self.inboxes: Mapping[str, RequestQueue] = MappingProxyType(self._inboxes)

    def register(self, worker: Registration) -> RequestQueue:
        """Register a worker with one inbox and return that inbox to Control."""
        existing = self._workers.get(worker.name)
        if existing is not None:
            if existing != worker:
                raise ValueError(f"Worker {worker.name!r} is already registered with different details.")
            return self._inboxes[worker.name]

        inbox = RequestQueue()
        self._workers[worker.name] = worker
        self._inboxes[worker.name] = inbox
        return inbox

    def ensure(self, worker_name: str) -> None:
        """Start a registered worker if it has no running process."""
        worker = self._workers.get(worker_name)
        if worker is None:
            raise ValueError(f"Worker {worker_name!r} is not registered.")

        process = self._processes.get(worker_name)
        if process is not None:
            if process.is_alive():
                return
            process.join()
            process.close()
            del self._processes[worker_name]

        start = self._starters.get(worker.entrypoint)
        if start is None:
            raise ValueError(f"No starter configured for {worker.entrypoint!r}.")

        self._processes[worker_name] = start(self._inboxes[worker_name])

    def stop(self) -> None:
        """Signal all running workers, then join and release their processes."""
        for name, process in self._processes.items():
            if process.is_alive():
                self._inboxes[name].send(Request("shutdown", "", "orchestrator", name, kind="shutdown"))

        for process in self._processes.values():
            process.join()
            process.close()
        self._processes.clear()
