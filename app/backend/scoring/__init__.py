"""Public risk scoring worker."""

from multiprocessing.process import BaseProcess

from app.src.worker import start as start_worker
from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue

from .scoring import score_matched_scenarios
from .worker import Scoring


def start(
    inbox: RequestQueue,
    *,
    pool: DataPool,
    transmit: Transmit,
    orchestrator: RequestQueue,
) -> BaseProcess:
    return start_worker(
        inbox,
        worker_name="scoring",
        operations={"score": Scoring()},
        pool=pool,
        transmit=transmit,
        orchestrator=orchestrator,
    )


__all__ = ("Scoring", "score_matched_scenarios", "start")
