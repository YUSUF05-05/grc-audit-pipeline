"""File-backed SQLite implementation; each async operation owns its connection."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from arch.backend.storage import codec, validation
from arch.models.orchestrator.state import State
from arch.models.storage.commit import Commit
from arch.models.storage.conflict import Conflict
from arch.models.storage.error import StorageError
from arch.models.storage.lease import Lease
from arch.models.storage.record import Record
from arch.models.storage.status import ActionState
from arch.models.storage.transaction import Transaction


_APPLICATION = 0x41524348
_VERSION = 1


class SQLiteStorage:
    """Use an explicit dedicated file, then await initialize() before other calls.

    No connection is shared across threads. Cancellation can interrupt the caller
    while a transaction finishes in its thread: retry its transaction identity.
    Leases fence storage writes, not communication queues or running processors.
    """

    def __init__(self, path: str | Path):
        if not isinstance(path, (str, Path)) or not str(path).strip() or str(path) == ":memory:" or str(path).startswith("file:"):
            raise ValueError("SQLiteStorage requires a dedicated database file path.")
        self.path = Path(path).expanduser().resolve()

    async def initialize(self) -> None:
        """Create/verify format version 1; reject unrelated databases and migrations."""
        await asyncio.to_thread(self._initialize)

    def _connect(self, *, create=False):
        address = str(self.path) if create else f"file:{quote(str(self.path), safe='/')}?mode=rw"
        connection = sqlite3.connect(address, uri=not create, timeout=5, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA synchronous=FULL")
            if not create and (
                connection.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION
                or connection.execute("PRAGMA user_version").fetchone()[0] != _VERSION
            ):
                raise sqlite3.DatabaseError("Not an initialized architecture storage database.")
            return connection
        except BaseException:
            connection.close()
            raise

    def _initialize(self):
        connection = self._connect(create=True)
        try:
            connection.execute("BEGIN IMMEDIATE")
            identity = connection.execute("PRAGMA application_id").fetchone()[0]
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if identity == _APPLICATION and version == _VERSION:
                if tables != {"execution", "action", "journal"}:
                    raise ValueError("Architecture storage schema is incomplete or incompatible.")
            elif identity or version or tables:
                raise ValueError("Refusing to initialize an unrelated or unsupported database.")
            else:
                connection.execute("CREATE TABLE execution (request_id TEXT PRIMARY KEY, revision INTEGER NOT NULL CHECK(revision>0), body TEXT NOT NULL)")
                connection.execute("""CREATE TABLE action (
                    request_id TEXT NOT NULL REFERENCES execution(request_id), action_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, position INTEGER NOT NULL, created_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','claimed','completed')),
                    claims INTEGER NOT NULL, expires_at TEXT, body TEXT NOT NULL,
                    PRIMARY KEY(request_id, action_id))""")
                connection.execute("""CREATE TABLE journal (
                    request_id TEXT NOT NULL REFERENCES execution(request_id), transaction_id TEXT NOT NULL,
                    body TEXT NOT NULL, receipt TEXT NOT NULL, PRIMARY KEY(request_id, transaction_id))""")
                connection.execute("CREATE INDEX available ON action(status, expires_at, created_at, request_id, revision, position, action_id)")
                connection.execute(f"PRAGMA application_id={_APPLICATION}")
                connection.execute(f"PRAGMA user_version={_VERSION}")
            connection.commit()
            connection.execute("PRAGMA journal_mode=WAL")
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @contextmanager
    def _connection(self, *, write=False):
        connection = self._connect()
        try:
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection
            if write:
                connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    async def _invoke(self, code, function, *arguments):
        try:
            return await asyncio.to_thread(function, *arguments)
        except (ValueError, TypeError, OverflowError) as exc:
            return StorageError(code, str(exc))
        except sqlite3.Error as exc:
            retryable = isinstance(exc, sqlite3.OperationalError) and any(word in str(exc).lower() for word in ("locked", "busy"))
            return StorageError("storage.unavailable" if retryable else "storage.failed", str(exc), retryable)

    @staticmethod
    def _unpack(body, kind):
        try:
            value = codec.loads(body)
            if type(value) is not kind:
                raise ValueError("Stored document has the wrong model type.")
            return value
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            raise sqlite3.DatabaseError("Stored architecture data is invalid or unsupported.") from exc

    def _state(self, connection, request_id):
        row = connection.execute("SELECT * FROM execution WHERE request_id=?", (request_id,)).fetchone()
        if row is None:
            return None
        state = self._unpack(row["body"], State)
        if (state.request_id, state.revision) != (row["request_id"], row["revision"]):
            raise sqlite3.DatabaseError("Stored execution indexes do not match its snapshot.")
        return state

    def _record(self, row):
        if row is None:
            return None
        record = self._unpack(row["body"], Record)
        indexed = (row["request_id"], row["action_id"], row["revision"], row["position"], row["created_at"], row["status"], row["claims"], row["expires_at"])
        expected = (record.request_id, record.action.action_id, record.revision, record.position,
                    validation.timestamp(record.created_at), record.state.value, record.claim_number,
                    validation.timestamp(record.lease.expires_at) if record.lease else None)
        if indexed != expected or record.claim_number < 0 or record.position < 0:
            raise sqlite3.DatabaseError("Stored action indexes do not match its record.")
        if record.state is ActionState.CLAIMED:
            if record.lease is None or record.claim_number != record.lease.generation or (
                record.lease.request_id, record.lease.action_id
            ) != (record.request_id, record.action.action_id):
                raise sqlite3.DatabaseError("Stored action lease is inconsistent.")
            if record.completed_at is not None or record.outcome is not None:
                raise sqlite3.DatabaseError("Claimed action contains completion evidence.")
        elif record.lease is not None or (record.state is ActionState.PENDING and (record.outcome is not None or record.completed_at is not None)):
            raise sqlite3.DatabaseError("Stored action status is inconsistent.")
        elif record.state is ActionState.COMPLETED and record.completed_at is None:
            raise sqlite3.DatabaseError("Completed action has no completion timestamp.")
        return record

    def _action(self, connection, request_id, action_id):
        return self._record(connection.execute("SELECT * FROM action WHERE request_id=? AND action_id=?", (request_id, action_id)).fetchone())

    @staticmethod
    def _save(connection, record, *, insert=False):
        columns = (record.revision, record.position, validation.timestamp(record.created_at), record.state.value,
                   record.claim_number, validation.timestamp(record.lease.expires_at) if record.lease else None,
                   codec.dumps(record), record.request_id, record.action.action_id)
        if insert:
            connection.execute("INSERT INTO action(revision,position,created_at,status,claims,expires_at,body,request_id,action_id) VALUES(?,?,?,?,?,?,?,?,?)", columns)
        else:
            connection.execute("UPDATE action SET revision=?,position=?,created_at=?,status=?,claims=?,expires_at=?,body=? WHERE request_id=? AND action_id=?", columns)

    async def load(self, requestId: str) -> State | StorageError | None:
        return await self._invoke("request.invalid", self._load, requestId)

    def _load(self, request_id):
        validation.values.text(request_id, "request_id")
        with self._connection() as connection:
            return self._state(connection, request_id)

    async def action(self, requestId: str, actionId: str) -> Record | StorageError | None:
        return await self._invoke("action.invalid", self._read_action, requestId, actionId)

    def _read_action(self, request_id, action_id):
        validation.values.text(request_id, "request_id")
        validation.values.text(action_id, "action_id")
        with self._connection() as connection:
            return self._action(connection, request_id, action_id)

    async def commit(self, transaction: Transaction, *, now: datetime) -> Commit | Conflict | StorageError:
        return await self._invoke("transaction.invalid", self._commit, transaction, now)

    def _commit(self, write, now):
        if type(write) is not Transaction:
            raise ValueError("commit requires a Transaction.")
        validation.values.text(write.id, "transaction_id")
        validation.values.text(write.request_id, "request_id")
        validation.values.clock(now)
        body = codec.dumps(write)
        with self._connection(write=True) as connection:
            journal = connection.execute("SELECT body,receipt FROM journal WHERE request_id=? AND transaction_id=?", (write.request_id, write.id)).fetchone()
            if journal is not None:
                if self._unpack(journal["body"], Transaction) != write:
                    return StorageError("transaction.reused", "Transaction ID already has different content.", request_id=write.request_id, transaction_id=write.id)
                return self._unpack(journal["receipt"], Commit)
            if write.decision is None and write.completion is None:
                raise ValueError("Transaction must contain a decision or completion.")
            current = self._state(connection, write.request_id)
            if write.decision is not None:
                expected = write.decision.expected_revision
                if expected is not None and (type(expected) is not int or expected < 1):
                    raise ValueError("Expected revision must be None or a positive integer.")
                actual = current.revision if current is not None else None
                if expected != actual:
                    return Conflict(write.id, write.request_id, expected, actual)
                validation.decision(write.decision, current, write.request_id)
            completed = None
            if write.completion is not None:
                ownership = write.completion.lease
                validation.lease(ownership)
                if ownership.request_id != write.request_id:
                    raise ValueError("Completion lease belongs to another request.")
                completed = self._owned(connection, ownership, now)
                if completed is None:
                    return StorageError("lease.lost", "Action lease is expired, missing or replaced.", request_id=write.request_id, action_id=ownership.action_id)
                validation.completion(write.completion, completed, write, current)
            snapshot = write.decision.state if write.decision is not None else current
            if snapshot is None:
                raise ValueError("Completion has no existing execution.")
            actions = write.decision.actions if write.decision is not None else ()
            records = tuple(Record(write.request_id, action, snapshot.revision, index, now) for index, action in enumerate(actions))
            for record in records:
                if self._action(connection, write.request_id, record.action.action_id) is not None:
                    return StorageError("action.conflict", "Action identity is already stored.", request_id=write.request_id, action_id=record.action.action_id)
            if write.decision is not None:
                connection.execute("INSERT INTO execution(request_id,revision,body) VALUES(?,?,?) ON CONFLICT(request_id) DO UPDATE SET revision=excluded.revision,body=excluded.body", (write.request_id, snapshot.revision, codec.dumps(snapshot)))
            for record in records:
                self._save(connection, record, insert=True)
            if completed is not None:
                self._save(connection, replace(completed, state=ActionState.COMPLETED, lease=None, completed_at=now, outcome=write.completion.outcome))
            receipt = Commit(write.id, write.request_id, snapshot.revision, tuple(action.action_id for action in actions),
                             completed.action.action_id if completed is not None else None, now)
            connection.execute("INSERT INTO journal(request_id,transaction_id,body,receipt) VALUES(?,?,?,?)", (write.request_id, write.id, body, codec.dumps(receipt)))
            return receipt

    @staticmethod
    def _lease_input(lease, now):
        if type(lease) is not Lease:
            raise ValueError("Operation requires a Lease.")
        codec.dumps(lease)
        validation.lease(lease)
        validation.values.clock(now)

    def _owned(self, connection, lease, now):
        record = self._action(connection, lease.request_id, lease.action_id)
        return record if record is not None and record.state is ActionState.CLAIMED and record.lease == lease and lease.acquired_at <= now < lease.expires_at else None

    async def claim(self, ownerId: str, *, now: datetime, lease_seconds: float, limit: int = 1) -> tuple[Record, ...] | StorageError:
        return await self._invoke("lease.invalid", self._claim, ownerId, now, lease_seconds, limit)

    def _claim(self, owner_id, now, seconds, limit):
        validation.values.text(owner_id, "owner_id")
        expires = validation.duration(now, seconds)
        if type(limit) is not int or limit < 1:
            raise ValueError("Claim limit must be a positive integer.")
        with self._connection(write=True) as connection:
            rows = connection.execute("SELECT * FROM action WHERE status='pending' OR (status='claimed' AND expires_at<=?) ORDER BY created_at,request_id,revision,position,action_id LIMIT ?", (validation.timestamp(now), limit)).fetchall()
            result = []
            for row in rows:
                previous = self._record(row)
                generation = previous.claim_number + 1
                ownership = Lease(previous.request_id, previous.action.action_id, owner_id, generation, uuid4().hex,
                                  now, expires, "reconcile" if previous.state is ActionState.CLAIMED else "execute")
                record = replace(previous, state=ActionState.CLAIMED, claim_number=generation, lease=ownership)
                self._save(connection, record)
                result.append(record)
            return tuple(result)

    async def renew(self, lease: Lease, *, now: datetime, lease_seconds: float) -> Lease | StorageError:
        return await self._invoke("lease.invalid", self._renew, lease, now, lease_seconds)

    def _renew(self, lease, now, seconds):
        self._lease_input(lease, now)
        expires = validation.duration(now, seconds)
        with self._connection(write=True) as connection:
            record = self._owned(connection, lease, now)
            if record is None:
                return StorageError("lease.lost", "Action lease is expired, missing or replaced.")
            renewed = replace(lease, expires_at=max(lease.expires_at, expires))
            self._save(connection, replace(record, lease=renewed))
            return renewed

    async def release(self, lease: Lease, *, now: datetime) -> Record | StorageError:
        return await self._invoke("lease.invalid", self._release, lease, now)

    def _release(self, lease, now):
        self._lease_input(lease, now)
        with self._connection(write=True) as connection:
            record = self._owned(connection, lease, now)
            if record is None:
                return StorageError("lease.lost", "Action lease is expired, missing or replaced.")
            pending = replace(record, state=ActionState.PENDING, lease=None)
            self._save(connection, pending)
            return pending
