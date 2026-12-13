"""Public risk treatment and audit card worker."""

from multiprocessing.process import BaseProcess
from pathlib import Path

from app.src.common import DATASET_PATH
from app.src.worker import start as start_worker
from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue

from .treatment import build_post_treatment_summary, build_rtp_and_audit_cards
from .worker import Treatment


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
        worker_name="treatment",
        operations={"treat": Treatment(dataset_path)},
        pool=pool,
        transmit=transmit,
        orchestrator=orchestrator,
    )


__all__ = ("Treatment", "build_post_treatment_summary", "build_rtp_and_audit_cards", "start")
