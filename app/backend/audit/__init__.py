"""Start the intake and assembly worker."""

from multiprocessing.process import BaseProcess

from app.src.worker import start as start_worker
from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue

from .worker import Assemble, Intake


def start(
    inbox: RequestQueue, *, pool: DataPool, transmit: Transmit, orchestrator: RequestQueue,
) -> BaseProcess:
    return start_worker(
        inbox, worker_name="audit", operations={"assess": Intake(), "assemble": Assemble()},
        pool=pool, transmit=transmit, orchestrator=orchestrator,
    )


__all__ = ("start",)
