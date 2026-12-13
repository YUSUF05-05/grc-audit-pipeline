"""Public Excel export worker."""

from multiprocessing.process import BaseProcess

from app.src.worker import start as start_worker
from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue

from .excel import build_workbook, export_xlsx, export_xlsx_bytes
from .worker import Excel


def start(
    inbox: RequestQueue,
    *,
    pool: DataPool,
    transmit: Transmit,
    orchestrator: RequestQueue,
) -> BaseProcess:
    return start_worker(
        inbox,
        worker_name="excel",
        operations={"export_xlsx": Excel()},
        pool=pool,
        transmit=transmit,
        orchestrator=orchestrator,
    )


__all__ = ("Excel", "build_workbook", "export_xlsx", "export_xlsx_bytes", "start")
