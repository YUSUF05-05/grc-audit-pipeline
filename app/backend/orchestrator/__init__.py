"""Start the orchestrator process."""

from collections.abc import Callable
from multiprocessing import Process
from multiprocessing.process import BaseProcess

from interface.src.stream import RequestQueue
from model.src.stream import Request

from .control import Control
from .task import run


def start(build: Callable[[], Control]) -> BaseProcess:
    """Start the orchestrator and construct its components in the child process."""
    process = Process(name="Orchestrator", target=run, args=(build,))
    process.start()
    return process


def stop(queue: RequestQueue) -> None:
    """Request a graceful shutdown through the orchestrator's main queue."""
    queue.send(Request("shutdown", "", "orchestrator", "orchestrator", kind="shutdown"))


__all__ = ("start", "stop")
