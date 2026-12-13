"""Public database worker implementation."""

from multiprocessing.process import BaseProcess
from pathlib import Path

from app.src.worker import start as start_worker
from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue

from .database import Database
from .worker import DatabaseWorker


def start(
    inbox: RequestQueue,
    *,
    path: str | Path,
    pool: DataPool,
    transmit: Transmit,
    orchestrator: RequestQueue,
    worker_name: str = "database",
) -> BaseProcess:
    worker = DatabaseWorker(Database(path))
    return start_worker(
        inbox,
        worker_name=worker_name,
        worker_type="database",
        operations={
            "get_status": worker,
            "get_result": worker,
            "save_progress": worker,
            "save_result": worker,
        },
        pool=pool,
        transmit=transmit,
        orchestrator=orchestrator,
    )


__all__ = ("Database", "DatabaseWorker", "start")
