"""Compose the orchestrator and register the application's real workers."""

from functools import partial
from pathlib import Path

from app.backend import audit, db, matching, scoring, treatment
from app.backend.conv import excel, pdf
from app.backend.orchestrator.api import API
from app.backend.orchestrator.control import Control
from app.backend.orchestrator.event import Event
from app.backend.orchestrator.supervisor import Supervisor
from app.backend.orchestrator.transmit import Transmit
from app.backend.orchestrator.workflow import assessment_core
from app.src.stream import DataPool, RequestQueue
from model.src.worker import Registration


def build(requests: RequestQueue, inbox: RequestQueue, pool: DataPool, database: Path) -> Control:
    transmit = Transmit(pool)
    shared = {"pool": pool, "transmit": transmit, "orchestrator": requests}
    workers = (
        ("audit", audit.start, ("assess", "assemble")),
        ("matching", matching.start, ("match",)),
        ("scoring", scoring.start, ("score",)),
        ("treatment", treatment.start, ("treat",)),
        ("pdf", pdf.start, ("export_pdf",)),
        ("excel", excel.start, ("export_xlsx",)),
        ("database", partial(db.start, path=database), ("get_status", "get_result", "save_progress", "save_result")),
    )
    supervisor = Supervisor({name: partial(start, **shared) for name, start, _ in workers})
    for name, _, operations in workers:
        supervisor.register(Registration(name, name, operations, name))
    return Control(
        requests, transmit, supervisor=supervisor, inboxes=supervisor.inboxes, pool=pool,
        api=API(), event=Event(), core=assessment_core(), database="database", callers={"handler": inbox},
        routes={
            "assess": "audit", "match": "matching", "score": "scoring", "treat": "treatment",
            "export_pdf": "pdf", "export_xlsx": "excel",
        },
    )
