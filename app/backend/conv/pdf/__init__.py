"""Public PDF export worker."""

from multiprocessing.process import BaseProcess

from app.src.worker import start as start_worker
from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue

from .pdf import build_story, export_pdf, export_pdf_bytes
from .worker import PDF


def start(
    inbox: RequestQueue,
    *,
    pool: DataPool,
    transmit: Transmit,
    orchestrator: RequestQueue,
) -> BaseProcess:
    return start_worker(
        inbox,
        worker_name="pdf",
        operations={"export_pdf": PDF()},
        pool=pool,
        transmit=transmit,
        orchestrator=orchestrator,
    )


__all__ = ("PDF", "build_story", "export_pdf", "export_pdf_bytes", "start")
