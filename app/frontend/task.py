"""Run the HTTP server and Handler thread in the frontend process."""

from multiprocessing.connection import Connection
from signal import SIG_IGN, SIGINT, signal
from threading import Thread

import uvicorn
from fastapi import FastAPI

from app.backend.orchestrator.transmit import Transmit
from app.src.stream import DataPool, RequestQueue

from .handler import Handler, create_router, start as start_handler
from .ui import mount


def run(
    requests: RequestQueue, inbox: RequestQueue, pool: DataPool, shutdown: Connection, host: str, port: int,
) -> None:
    signal(SIGINT, SIG_IGN)
    handler = Handler(requests, inbox, pool=pool, transmit=Transmit(pool))
    thread = start_handler(handler)
    app = FastAPI(title="AuditFlow GRC")
    app.include_router(create_router(handler))
    mount(app)
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, timeout_graceful_shutdown=5))

    def wait_for_shutdown() -> None:
        # Closing the parent's end wakes this thread with EOF.
        with shutdown:
            try:
                shutdown.recv_bytes()
            except EOFError:
                pass
        server.should_exit = True
        handler.stop()

    watcher = Thread(target=wait_for_shutdown, name="Frontend shutdown", daemon=True)
    watcher.start()
    try:
        server.run()
        if not server.started and not server.should_exit:
            raise SystemExit(1)
    finally:
        handler.stop()
        thread.join()
