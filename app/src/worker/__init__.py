"""Start a generic computation worker process."""

from collections.abc import Mapping
from multiprocessing import Process
from multiprocessing.process import BaseProcess
from typing import Any

from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue
from interface.src.worker import Computation

from .task import run


def start(
    inbox: RequestQueue,
    *,
    worker_name: str,
    operations: Mapping[str, Computation[Any, Any, Any]],
    pool: DataPool,
    transmit: Transmit,
    orchestrator: RequestQueue,
    worker_type: str | None = None,
) -> BaseProcess:
    process = Process(
        name=worker_name,
        target=run,
        args=(inbox,),
        kwargs={
            "worker_name": worker_name,
            "operations": operations,
            "pool": pool,
            "transmit": transmit,
            "orchestrator": orchestrator,
            "worker_type": worker_type,
        },
    )
    process.start()
    return process


__all__ = ("run", "start")
