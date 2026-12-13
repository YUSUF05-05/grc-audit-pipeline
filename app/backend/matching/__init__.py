"""Public threat matching worker."""

from multiprocessing.process import BaseProcess
from pathlib import Path

from app.src.common import DATASET_PATH
from app.src.worker import start as start_worker
from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue

from .matching import match_threats
from .worker import Matching


def start(
    inbox: RequestQueue,
    *,
    pool: DataPool,
    transmit: Transmit,
    orchestrator: RequestQueue,
    dataset_path: Path = DATASET_PATH,
) -> BaseProcess:
    return start_worker(
        inbox,
        worker_name="matching",
        operations={"match": Matching(dataset_path)},
        pool=pool,
        transmit=transmit,
        orchestrator=orchestrator,
    )


__all__ = ("Matching", "match_threats", "start")
