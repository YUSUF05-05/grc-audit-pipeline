"""Run the worker's input, process, and output steps."""

from collections.abc import Mapping
from typing import Any

from interface.src.stream import DataPool
from interface.src.worker import Computation
from model.src.stream import JSONValue, Request


def execute(
    request: Request,
    worker_name: str,
    operations: Mapping[str, Computation[Any, Any, Any]],
    pool: DataPool,
) -> JSONValue:
    if request.kind != "request" or request.dest != worker_name:
        raise ValueError("Request does not belong to this worker.")
    operation = operations.get(request.operation) if request.operation is not None else None
    if operation is None:
        raise ValueError("Operation is not registered for this worker.")

    payload = None
    if request.data_id is not None:
        data = pool.get(request.data_id)
        if (data.data_id, data.src, data.dest) != (request.data_id, request.src, request.dest):
            raise ValueError("Stored payload does not match the request.")
        payload = data.payload

    prepared = operation.input(request, payload)
    result = operation.process(prepared)
    return operation.output(result)
