"""Start the frontend process."""

from multiprocessing import Process
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess

from app.src.stream import DataPool, RequestQueue

from .task import run


def start(
    requests: RequestQueue, inbox: RequestQueue, pool: DataPool, shutdown: Connection, *, host: str, port: int,
) -> BaseProcess:
    process = Process(name="AuditFlow frontend", target=run, args=(requests, inbox, pool, shutdown, host, port))
    process.start()
    return process


__all__ = ("start",)
