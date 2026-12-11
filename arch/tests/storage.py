"""Persistence port/model checks; these do not implement or test a database."""

from __future__ import annotations

import ast
import inspect
from dataclasses import FrozenInstanceError, replace
from datetime import timedelta
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

from arch.interfaces.storage import StorageInterface
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.transfer import Transfer
from arch.models.storage.commit import Commit
from arch.models.storage.completion import Completion
from arch.models.storage.conflict import Conflict
from arch.models.storage.error import StorageError
from arch.models.storage.lease import Lease
from arch.models.storage.record import Record
from arch.models.storage.status import ActionState
from arch.models.storage.transaction import Transaction
from arch.tests.cancellation import cancel, stopped
from arch.tests.core import NOW, dispatched, dispatching, eventof, queued, resultof, starting, taskof


def lease(state, action, *, generation=1, mode="execute"):
    return Lease(state.request_id, action.action_id, "executor-A", generation,
                 f"opaque-token-{generation}", NOW, NOW + timedelta(seconds=30), mode)


def test_storage_port_declares_async_operations_with_explicit_clock_and_ownership():
    names = ("load", "action", "commit", "claim", "renew", "release")
    for name in names:
        method = getattr(StorageInterface, name)
        assert inspect.iscoroutinefunction(method)
        get_type_hints(method)
    for name in ("commit", "claim", "renew", "release"):
        parameter = inspect.signature(getattr(StorageInterface, name)).parameters["now"]
        assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
        assert parameter.default is inspect.Parameter.empty
    assert inspect.signature(StorageInterface.claim).parameters["limit"].default == 1
    assert get_type_hints(StorageInterface.commit)["transaction"] is Transaction
    assert set(get_args(get_type_hints(StorageInterface.commit)["return"])) == {Commit, Conflict, StorageError}
    assert get_type_hints(StorageInterface.renew)["lease"] is Lease
    assert get_type_hints(StorageInterface.release)["lease"] is Lease


def test_runtime_protocol_presence_check_does_not_claim_adapter_semantics():
    async def unavailable(*args, **kwargs):
        raise NotImplementedError("Test-only shape, no storage implementation")

    shape = type("PortShape", (), {name: unavailable for name in ("load", "action", "commit", "claim", "renew", "release")})
    assert isinstance(shape(), StorageInterface)
    assert not isinstance(object(), StorageInterface)


@pytest.mark.parametrize("model", [Lease, Record, Completion, Transaction, Commit, Conflict, StorageError])
def test_storage_model_type_hints_resolve_without_backend_adapters(model):
    assert get_type_hints(model)


def test_transaction_carries_unmodified_core_decision_and_opaque_payload():
    core, initial = dispatching()
    action = initial.actions[0]
    transaction = Transaction("transaction-start", initial.state.request_id, initial)
    pending = Record(initial.state.request_id, action, initial.state.revision, 0, NOW)
    assert transaction.decision is initial
    assert transaction.decision.expected_revision is None
    assert pending.action is action
    assert pending.action.data is initial.state.input
    assert pending.action.data.reference == initial.state.input.reference
    assert pending.state is ActionState.PENDING
    assert pending.lease is pending.completed_at is pending.outcome is None
    assert pending.claim_number == 0
    assert core.decide(None, starting(), now=NOW) == initial
    with pytest.raises(FrozenInstanceError):
        transaction.id = "different-id"


def test_dispatch_confirmation_and_next_snapshot_fit_one_atomic_transaction():
    core, initial = dispatching()
    action = initial.actions[0]
    ownership = lease(initial.state, action)
    outcome = dispatched(initial.state, action)
    decision = core.decide(initial.state, outcome, now=NOW)
    transaction = Transaction("transaction-dispatched", initial.state.request_id, decision, Completion(ownership, outcome))
    assert transaction.decision.expected_revision == initial.state.revision
    assert transaction.decision.state.revision == initial.state.revision + 1
    assert transaction.completion.outcome.command_id == transaction.decision.command_id
    assert transaction.completion.lease.action_id == outcome.action_id
    assert transaction.completion.outcome.receipt is outcome.receipt
    receipt = Commit(transaction.id, transaction.request_id, decision.state.revision,
                     tuple(item.action_id for item in decision.actions), action.action_id, NOW)
    assert receipt.completed_action_id == transaction.completion.lease.action_id
    assert receipt.action_ids == ()


def test_transfer_completion_preserves_actual_new_message_receipt_as_durable_evidence():
    core, state = queued()
    state = core.decide(state, resultof(state), now=NOW).state
    forwarding = core.decide(state, eventof(state), now=NOW)
    action = forwarding.actions[0]
    assert isinstance(action, Transfer)
    outcome = dispatched(forwarding.state, action, message_id="actual-transferred-message")
    decision = core.decide(forwarding.state, outcome, now=NOW)
    completion = Completion(lease(forwarding.state, action, generation=2, mode="reconcile"), outcome)
    transaction = Transaction("transaction-reconciled-transfer", state.request_id, decision, completion)
    completed = Record(state.request_id, action, forwarding.state.revision, 0, NOW,
                       ActionState.COMPLETED, 2, completed_at=NOW, outcome=outcome)
    assert transaction.completion.lease.mode == "reconcile"
    assert completed.outcome.receipt.message_id == "actual-transferred-message"
    assert completed.outcome.receipt.message_id != completed.action.request.message_id
    assert completed.lease is None
    assert completed.outcome is transaction.completion.outcome


def test_stop_feedback_and_finish_effect_have_distinct_completion_payloads():
    core, state = queued()
    stopping = core.decide(state, cancel(state), now=NOW)
    stop = stopping.actions[0]
    outcome = stopped(stopping.state, stop)
    finished = core.decide(stopping.state, outcome, now=NOW)
    stoppedwrite = Transaction("transaction-stopped", state.request_id, finished, Completion(lease(state, stop), outcome))
    assert stoppedwrite.completion.outcome is outcome
    finish = finished.actions[0]
    assert isinstance(finish, Finish)
    projection = Transaction("transaction-projected", state.request_id, completion=Completion(lease(state, finish)))
    assert projection.decision is None
    assert projection.completion.outcome is None
    assert projection.completion.lease.action_id == finish.action_id


def test_noop_core_feedback_can_be_acknowledged_without_inventing_an_execution_revision():
    core, initial = dispatching()
    action = initial.actions[0]
    outcome = dispatched(initial.state, action)
    state = core.decide(initial.state, outcome, now=NOW).state
    noop = core.decide(state, outcome, now=NOW)
    write = Transaction("transaction-stale-feedback", state.request_id, noop, Completion(lease(state, action), outcome))
    assert write.decision.state is state
    assert write.decision.expected_revision == state.revision
    assert write.decision.state.revision == state.revision
    assert write.decision.actions == ()


def test_lease_fencing_and_reconciliation_mode_are_separate_from_computation_attempt_count():
    _, initial = dispatching()
    action = initial.actions[0]
    first = lease(initial.state, action)
    recovery = replace(first, owner_id="executor-B", generation=2, token="fresh-token", mode="reconcile",
                       acquired_at=first.expires_at, expires_at=first.expires_at + timedelta(seconds=30))
    record = Record(initial.state.request_id, action, initial.state.revision, 0, NOW, ActionState.CLAIMED, 2, recovery)
    assert record.claim_number == record.lease.generation == 2
    assert taskof(initial.state).attempt_number == 1
    assert record.lease.action_id == first.action_id
    assert record.lease.token != first.token
    assert record.lease.mode == "reconcile"
    with pytest.raises(FrozenInstanceError):
        recovery.mode = "execute"


def test_conflict_and_storage_failure_are_distinct_from_absent_execution_and_core_errors():
    conflict = Conflict("transaction", "request", expected_revision=1, actual_revision=2)
    absent = Conflict("transaction-absent", "request", expected_revision=1, actual_revision=None)
    error = StorageError("lease.lost", "Lease is no longer owned", request_id="request", action_id="action")
    assert conflict.expected_revision != conflict.actual_revision
    assert absent.actual_revision is None
    assert error.code == "lease.lost" and not error.retryable
    assert not isinstance(conflict, StorageError)
    with pytest.raises(FrozenInstanceError):
        conflict.actual_revision = 1


def test_action_union_and_storage_sources_have_no_runtime_or_database_dependencies():
    assert set(get_args(get_type_hints(Record)["action"])) == {Dispatch, Transfer, Stop, Finish}
    root = Path(__file__).resolve().parents[1]
    paths = [root / "interfaces/storage.py", *(root / "models/storage").glob("*.py")]
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(("arch.backend", "backend.", "asyncio", "sqlite3", "pathlib", "socket")), path
            if isinstance(node, ast.Import):
                assert not any(alias.name.startswith(("sqlite3", "asyncio", "socket")) for alias in node.names), path
