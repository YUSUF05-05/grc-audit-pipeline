"""Own the two application processes and their shared resources."""

from argparse import ArgumentParser
from functools import partial
from multiprocessing import Manager, Pipe
from multiprocessing.connection import wait
from pathlib import Path
from signal import SIGINT, SIGTERM, signal
from threading import Event as StopRequested

from .backend.orchestrator import start as start_backend, stop as stop_backend
from .backend.registry import build
from .frontend import start as start_frontend
from .src.stream import DataPool, RequestQueue


def main() -> None:
    parser = ArgumentParser(description="Start AuditFlow GRC.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=Path.home() / ".local/share/auditflow/audit.sqlite3")
    args = parser.parse_args()
    args.database.parent.mkdir(parents=True, exist_ok=True)

    stopped = StopRequested()
    signal(SIGINT, lambda *_: stopped.set())
    signal(SIGTERM, lambda *_: stopped.set())
    with Manager() as manager:
        requests, inbox = RequestQueue(), RequestQueue()
        pool = DataPool(manager.dict())
        backend = start_backend(partial(build, requests, inbox, pool, args.database))
        frontend = None
        receive_shutdown, send_shutdown = Pipe(duplex=False)
        try:
            with receive_shutdown:
                frontend = start_frontend(requests, inbox, pool, receive_shutdown, host=args.host, port=args.port)
            while not stopped.is_set():
                if wait([frontend.sentinel, backend.sentinel], timeout=0.25):
                    break
        finally:
            send_shutdown.close()
            if frontend is not None:
                frontend.join()
            if backend.is_alive():
                stop_backend(requests)
            backend.join()

        exit_code = (frontend.exitcode if frontend is not None else 0) or backend.exitcode
        if frontend is not None:
            frontend.close()
        backend.close()
        if exit_code:
            raise SystemExit(exit_code)
