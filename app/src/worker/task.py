"""Run a worker controller and its computation thread."""

from collections.abc import Mapping
from threading import Thread
from typing import Any

from interface.backend.orchestrator.transmit import Transmit
from interface.src.stream import DataPool, RequestQueue
from interface.src.worker import Computation

from .controller import Control
from .process import execute


def _run_computation(
    control: Control,
    worker_name: str,
    operations: Mapping[str, Computation[Any, Any, Any]],
    pool: DataPool,
) -> None:
    while (work := control.take()) is not None:
        request, outcome = work
        control.state(request.request_id, "processing")
        try:
            output = execute(request, worker_name, operations, pool)
        except BaseException as error:
            outcome.set_exception(error)
        else:
            outcome.set_result(output)


def run(
    inbox: RequestQueue,
    *,
    worker_name: str,
    operations: Mapping[str, Computation[Any, Any, Any]],
    pool: DataPool,
    transmit: Transmit,
    orchestrator: RequestQueue,
    worker_type: str | None = None,
) -> None:
    control = Control(inbox, worker_name, worker_type or worker_name, transmit, orchestrator)
    computation = Thread(
        target=_run_computation, args=(control, worker_name, operations, pool), name="Computation",
    )
    computation.start()
    try:
        control.run()
    finally:
        control.close()
        computation.join()
