"""SQLite operations for job progress and final outcomes."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from model.src.stream import JSONValue


class Database:
    def __init__(self, path: str | Path) -> None:
        self._path = path

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path)) as connection, connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS jobs (job_id TEXT PRIMARY KEY, progress TEXT, result TEXT)"
            )
            yield connection

    def save_progress(self, job_id: str, payload: JSONValue) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO jobs (job_id, progress) VALUES (?, ?) "
                "ON CONFLICT (job_id) DO UPDATE SET progress = excluded.progress",
                (job_id, json.dumps(payload)),
            )

    def save_result(self, job_id: str, payload: JSONValue) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO jobs (job_id, result) VALUES (?, ?) "
                "ON CONFLICT (job_id) DO UPDATE SET result = excluded.result",
                (job_id, json.dumps(payload)),
            )

    def get_status(self, job_id: str) -> JSONValue:
        with self._connection() as connection:
            row = connection.execute("SELECT progress FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None or row[0] is None:
            return {"message": "No progress has been recorded yet."}
        return json.loads(row[0])

    def get_result(self, job_id: str) -> JSONValue:
        with self._connection() as connection:
            row = connection.execute("SELECT result FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return None if row is None or row[0] is None else json.loads(row[0])
