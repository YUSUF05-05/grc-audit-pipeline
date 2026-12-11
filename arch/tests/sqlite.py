"""Behavioral persistence, atomicity, fencing and recovery tests on temporary files."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import subprocess
import sys
import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from arch.backend.storage import codec
from arch.backend.storage.sqlite import SQLiteStorage
from arch.interfaces.storage import StorageInterface
from arch.models.message.data import Data
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.progress import TaskState
from arch.models.storage.commit import Commit
from arch.models.storage.completion import Completion
from arch.models.storage.conflict import Conflict
from arch.models.storage.error import StorageError
from arch.models.storage.status import ActionState
from arch.models.storage.transaction import Transaction
from arch.tests.cancellation import cancel, stopped
from arch.tests.core import NOW, change_phase, dispatched, dispatching, eventof, resultof, starting, taskof
from arch.tests.recovery import tick


@pytest.fixture
def store(tmp_path):
    value = SQLiteStorage(tmp_path / "architecture.db")
    asyncio.run(value.initialize())
    return value


async def seed(store, command=None):
    core, initial = dispatching(command)
    receipt = await store.commit(Transaction("initial", initial.state.request_id, initial), now=NOW)
    assert isinstance(receipt, Commit), receipt
    return core, initial


async def delivered(store, command=None):
    core, initial = await seed(store, command)
    record, = await store.claim("executor", now=NOW, lease_seconds=100)
    outcome = dispatched(initial.state, record.action)
    decision = core.decide(initial.state, outcome, now=NOW)
    write = Transaction("delivered", initial.state.request_id, decision, Completion(record.lease, outcome))
    assert isinstance(await store.commit(write, now=NOW), Commit)
    return core, decision.state


def test_initial_state_actions_and_journal_survive_reopen_with_typed_opaque_payload(store):
    async def run():
        command = starting()
        opaque = replace(command.data, content=b"\x00\xffnot a domain JSON object", reference=None)
        core, initial = await seed(store, replace(command, data=opaque))
        reopened = SQLiteStorage(store.path)
        await reopened.initialize()
        assert isinstance(reopened, StorageInterface)
        loaded = await reopened.load(initial.state.request_id)
        assert loaded == initial.state and loaded is not initial.state
        assert type(loaded.tasks) is tuple
        assert loaded.input.content == opaque.content
        assert loaded.tasks[-1].state is TaskState.DISPATCHING
        action = initial.actions[0]
        record = await reopened.action(loaded.request_id, action.action_id)
        assert record.action == action
        assert record.state is ActionState.PENDING
        assert record.position == 0 and record.revision == 1
        assert await reopened.load("missing") is None
        assert await reopened.action(loaded.request_id, "missing") is None
        assert core.decide(None, replace(command, data=opaque), now=NOW) == initial
    asyncio.run(run())


def test_transaction_replay_returns_original_receipt_and_rejects_changed_content(store):
    async def run():
        _, initial = await seed(store)
        write = Transaction("initial", initial.state.request_id, initial)
        original = await store.commit(write, now=NOW)
        again = await SQLiteStorage(store.path).commit(write, now=NOW + timedelta(days=1))
        assert again == original and again.committed_at == NOW
        different = replace(write, decision=replace(initial, command_id="different-command"))
        rejected = await store.commit(different, now=NOW)
        assert rejected.code == "transaction.reused"
        assert await store.load(initial.state.request_id) == initial.state
        assert len(await store.claim("executor", now=NOW, lease_seconds=30, limit=10)) == 1
    asyncio.run(run())


def test_concurrent_compare_and_swap_has_one_winner_and_conflict_can_be_recomputed(store):
    async def run():
        core, initial = await seed(store)
        outcomes = [dispatched(initial.state, initial.actions[0], command_id=f"sent-{index}") for index in range(2)]
        writes = [Transaction(f"write-{index}", initial.state.request_id,
                              core.decide(initial.state, outcome, now=NOW)) for index, outcome in enumerate(outcomes)]
        other = SQLiteStorage(store.path)
        results = await asyncio.gather(store.commit(writes[0], now=NOW), other.commit(writes[1], now=NOW))
        assert sum(isinstance(result, Commit) for result in results) == 1
        assert sum(isinstance(result, Conflict) for result in results) == 1
        loser = next(index for index, result in enumerate(results) if isinstance(result, Conflict))
        assert results[loser].actual_revision == 2
        latest = await store.load(initial.state.request_id)
        recomputed = core.decide(latest, outcomes[loser], now=NOW)
        assert recomputed.state == latest and recomputed.actions == ()
        receipt = await store.commit(replace(writes[loser], decision=recomputed), now=NOW)
        assert isinstance(receipt, Commit) and receipt.revision == 2
        assert await store.load(latest.request_id) == latest
    asyncio.run(run())


@pytest.mark.parametrize("change", [
    lambda d: replace(d, error=CoreError("rejected", "No write")),
    lambda d: replace(d, state=None),
    lambda d: replace(d, state=replace(d.state, revision=9)),
    lambda d: replace(d, state=replace(d.state, correlation_id="other-correlation")),
    lambda d: replace(d, state=replace(d.state, input=replace(d.state.input, reference="different-reference"))),
    lambda d: replace(d, state=replace(d.state, workflow=replace(d.state.workflow, version="other-version"))),
    lambda d: replace(d, actions=(d.actions[0], d.actions[0])),
    lambda d: replace(d, actions=(replace(d.actions[0], target_worker_id="wrong-target"),)),
])
def test_invalid_writes_cannot_partially_modify_execution_or_reserve_transaction_id(store, change):
    async def run():
        core, initial = await seed(store)
        # This candidate deliberately tries to republish the same root action.
        candidate = replace(initial, command_id="next", expected_revision=1,
                            state=replace(initial.state, revision=2, seen_commands=(*initial.state.seen_commands, "next")))
        invalid = await store.commit(Transaction("retryable-id", initial.state.request_id, change(candidate)), now=NOW)
        assert isinstance(invalid, StorageError), invalid
        assert await store.load(initial.state.request_id) == initial.state
        good = core.decide(initial.state, dispatched(initial.state, initial.actions[0]), now=NOW)
        receipt = await store.commit(Transaction("retryable-id", initial.state.request_id, good), now=NOW)
        assert isinstance(receipt, Commit)
    asyncio.run(run())


def test_action_identity_collision_does_not_advance_revision(store):
    async def run():
        _, initial = await seed(store)
        candidate = replace(initial, command_id="next", expected_revision=1, state=replace(initial.state, revision=2))
        result = await store.commit(Transaction("collision", initial.state.request_id, candidate), now=NOW)
        assert result.code == "action.conflict"
        assert await store.load(initial.state.request_id) == initial.state
    asyncio.run(run())


def test_competing_executors_never_claim_the_same_unexpired_action(store):
    async def run():
        _, initial = await seed(store)
        stores = [SQLiteStorage(store.path) for _ in range(6)]
        results = await asyncio.gather(*(value.claim(f"executor-{index}", now=NOW, lease_seconds=30) for index, value in enumerate(stores)))
        records = [record for batch in results for record in batch]
        assert len(records) == 1
        assert records[0].lease.mode == "execute" and records[0].lease.generation == 1
        assert taskof(await store.load(initial.state.request_id)).attempt_number == 1
        assert await store.action(initial.state.request_id, records[0].action.action_id) == records[0]
    asyncio.run(run())


def test_expired_claim_is_reconciled_and_old_ownership_cannot_release_or_complete(store):
    async def run():
        core, initial = await seed(store)
        old, = await store.claim("old-owner", now=NOW, lease_seconds=10)
        fresh, = await SQLiteStorage(store.path).claim("recovery", now=NOW + timedelta(seconds=10), lease_seconds=20)
        assert fresh.lease.mode == "reconcile" and fresh.lease.generation == 2
        assert fresh.lease.token != old.lease.token
        assert (await store.release(old.lease, now=NOW + timedelta(seconds=11))).code == "lease.lost"
        outcome = dispatched(initial.state, old.action)
        write = Transaction("effect", initial.state.request_id, core.decide(initial.state, outcome, now=NOW), Completion(old.lease, outcome))
        assert (await store.commit(write, now=NOW + timedelta(seconds=11))).code == "lease.lost"
        assert await store.load(initial.state.request_id) == initial.state
        # Reconciliation found the actual receipt; no external effect is repeated.
        recovered = replace(write, completion=Completion(fresh.lease, outcome))
        receipt = await store.commit(recovered, now=NOW + timedelta(seconds=11))
        assert isinstance(receipt, Commit)
        completed = await store.action(initial.state.request_id, old.action.action_id)
        assert completed.state is ActionState.COMPLETED and completed.lease is None
        assert completed.outcome == outcome and completed.claim_number == 2
        assert await store.claim("other", now=NOW + timedelta(days=1), lease_seconds=30) == ()
        assert await store.commit(recovered, now=NOW + timedelta(days=1)) == receipt
    asyncio.run(run())


def test_renewal_preserves_fencing_and_never_shortens_a_lease(store):
    async def run():
        await seed(store)
        record, = await store.claim("owner", now=NOW, lease_seconds=30)
        unchanged = await store.renew(record.lease, now=NOW + timedelta(seconds=1), lease_seconds=1)
        assert unchanged == record.lease
        extended = await store.renew(unchanged, now=NOW + timedelta(seconds=5), lease_seconds=60)
        assert extended.expires_at == NOW + timedelta(seconds=65)
        assert (extended.token, extended.generation, extended.mode) == (record.lease.token, record.lease.generation, record.lease.mode)
        assert (await store.release(record.lease, now=NOW + timedelta(seconds=6))).code == "lease.lost"
        assert (await store.renew(extended, now=extended.expires_at, lease_seconds=1)).code == "lease.lost"
    asyncio.run(run())


def test_release_only_changes_action_ownership_and_next_claim_keeps_generation_history(store):
    async def run():
        _, initial = await seed(store)
        first, = await store.claim("one", now=NOW, lease_seconds=10)
        pending = await store.release(first.lease, now=NOW + timedelta(seconds=1))
        assert pending.state is ActionState.PENDING and pending.lease is None and pending.claim_number == 1
        assert await store.load(initial.state.request_id) == initial.state
        second, = await store.claim("two", now=NOW + timedelta(seconds=2), lease_seconds=10)
        assert second.lease.mode == "execute" and second.lease.generation == 2
        third, = await store.claim("three", now=NOW + timedelta(seconds=12), lease_seconds=10)
        fourth, = await store.claim("four", now=NOW + timedelta(seconds=22), lease_seconds=10)
        assert third.lease.mode == fourth.lease.mode == "reconcile"
        assert fourth.claim_number == 4
    asyncio.run(run())


def test_claim_order_preserves_decision_positions_and_normalizes_clock_offsets(store):
    async def run():
        command = starting()
        other = replace(command.workflow.phases[0], id="another")
        command = replace(command, workflow=replace(command.workflow, phases=(*command.workflow.phases, other)))
        _, initial = await seed(store, command)
        records = await store.claim("owner", now=NOW.astimezone(timezone(timedelta(hours=1))), lease_seconds=10, limit=10)
        assert [record.position for record in records] == [0, 1]
        assert [record.action.phase_id for record in records] == ["another", "prepare"]
        assert all(record.lease.expires_at == NOW + timedelta(seconds=10) for record in records)
    asyncio.run(run())


@pytest.mark.parametrize("seconds,limit", [(0, 1), (-1, 1), (True, 1), (float("nan"), 1), (float("inf"), 1), (1e300, 1), (1, 0), (1, True)])
def test_invalid_claim_parameters_leave_pending_work_untouched(store, seconds, limit):
    async def run():
        _, initial = await seed(store)
        rejected = await store.claim("owner", now=NOW, lease_seconds=seconds, limit=limit)
        assert isinstance(rejected, StorageError)
        record = await store.action(initial.state.request_id, initial.actions[0].action_id)
        assert record.state is ActionState.PENDING
    asyncio.run(run())


def test_atomic_stop_completion_rolls_back_state_new_finish_and_completion_on_late_failure(store):
    async def run():
        core, state = await delivered(store)
        stopping = core.decide(state, cancel(state), now=NOW)
        assert isinstance(await store.commit(Transaction("cancel", state.request_id, stopping), now=NOW), Commit)
        stop, = await store.claim("executor", now=NOW, lease_seconds=100)
        outcome = stopped(stopping.state, stop.action)
        final = core.decide(stopping.state, outcome, now=NOW)
        write = Transaction("finish-stop", state.request_id, final, Completion(stop.lease, outcome))
        with sqlite3.connect(store.path) as connection:
            connection.execute("CREATE TRIGGER failjournal BEFORE INSERT ON journal WHEN NEW.transaction_id='finish-stop' BEGIN SELECT RAISE(ABORT,'injected storage failure'); END")
        rejected = await store.commit(write, now=NOW)
        assert isinstance(rejected, StorageError)
        assert await store.load(state.request_id) == stopping.state
        assert await store.action(state.request_id, stop.action.action_id) == stop
        assert await store.action(state.request_id, final.actions[0].action_id) is None
        with sqlite3.connect(store.path) as connection:
            assert connection.execute("SELECT COUNT(*) FROM journal WHERE transaction_id='finish-stop'").fetchone()[0] == 0
            connection.execute("DROP TRIGGER failjournal")
        committed = await store.commit(write, now=NOW)
        assert isinstance(committed, Commit)
        assert await store.load(state.request_id) == final.state
        assert (await store.action(state.request_id, stop.action.action_id)).state is ActionState.COMPLETED
        finish, = await store.claim("projector", now=NOW, lease_seconds=30)
        projected = await store.commit(Transaction("projected", state.request_id, completion=Completion(finish.lease)), now=NOW)
        assert isinstance(projected, Commit) and projected.revision == final.state.revision
        assert await store.load(state.request_id) == final.state
        assert (await store.action(state.request_id, finish.action.action_id)).state is ActionState.COMPLETED
    asyncio.run(run())


def test_transfer_actual_receipt_and_typed_state_are_persisted_atomically(store):
    async def run():
        core, state = await delivered(store)
        result = core.decide(state, resultof(state), now=NOW)
        assert isinstance(await store.commit(Transaction("result", state.request_id, result), now=NOW), Commit)
        forwarding = core.decide(result.state, eventof(state), now=NOW)
        assert isinstance(await store.commit(Transaction("completion", state.request_id, forwarding), now=NOW), Commit)
        transfer, = await store.claim("executor", now=NOW, lease_seconds=30)
        outcome = dispatched(forwarding.state, transfer.action, message_id="actual-new-message")
        accepted = core.decide(forwarding.state, outcome, now=NOW)
        write = Transaction("transferred", state.request_id, accepted, Completion(transfer.lease, outcome))
        assert isinstance(await store.commit(write, now=NOW), Commit)
        reopened = SQLiteStorage(store.path)
        record = await reopened.action(state.request_id, transfer.action.action_id)
        assert record.outcome.receipt.message_id == "actual-new-message"
        assert record.outcome.receipt.message_id != record.action.request.message_id
        assert await reopened.load(state.request_id) == accepted.state
    asyncio.run(run())


def test_completion_rejects_wrong_feedback_without_acknowledging_or_advancing_state(store):
    async def run():
        core, initial = await seed(store)
        record, = await store.claim("executor", now=NOW, lease_seconds=30)
        outcome = dispatched(initial.state, record.action)
        decision = core.decide(initial.state, outcome, now=NOW)
        for changed in (replace(outcome, action_id="wrong-action"), replace(outcome, correlation_id="wrong-correlation"),
                        replace(outcome, receipt=replace(outcome.receipt, message_id="wrong-message")),
                        replace(outcome, command_id="wrong-command")):
            write = Transaction("bad-feedback", initial.state.request_id, decision, Completion(record.lease, changed))
            rejected = await store.commit(write, now=NOW)
            assert rejected.code == "transaction.invalid"
            assert await store.load(initial.state.request_id) == initial.state
            assert await store.action(initial.state.request_id, record.action.action_id) == record
    asyncio.run(run())


def test_stale_feedback_completion_preserves_execution_revision(store):
    async def run():
        core, initial = await seed(store)
        outcome = dispatched(initial.state, initial.actions[0])
        updated = core.decide(initial.state, outcome, now=NOW)
        assert isinstance(await store.commit(Transaction("state-first", initial.state.request_id, updated), now=NOW), Commit)
        record, = await store.claim("executor", now=NOW, lease_seconds=30)
        noop = core.decide(updated.state, outcome, now=NOW)
        receipt = await store.commit(Transaction("acknowledge-stale", initial.state.request_id, noop,
                                                 Completion(record.lease, outcome)), now=NOW)
        assert isinstance(receipt, Commit) and receipt.revision == updated.state.revision
        assert await store.load(initial.state.request_id) == updated.state
        assert (await store.action(initial.state.request_id, record.action.action_id)).state is ActionState.COMPLETED
    asyncio.run(run())


def test_timeout_stop_and_delayed_retry_recover_from_persisted_snapshots(store):
    async def run():
        command = starting()
        command = replace(command, workflow=change_phase(command.workflow, 0, policy=Policy(2, 5, 10)))
        core, state = await delivered(store, command)
        assert taskof(state).deadline == NOW + timedelta(seconds=10)
        timedout = core.decide(state, tick(state), now=NOW + timedelta(seconds=10))
        receipt = await store.commit(Transaction("timeout", state.request_id, timedout), now=NOW + timedelta(seconds=10))
        assert isinstance(receipt, Commit)
        reopened = SQLiteStorage(store.path)
        restored = await reopened.load(state.request_id)
        assert restored == timedout.state
        assert taskof(restored).state is TaskState.TIMING_OUT
        stop, = await reopened.claim("recovery", now=NOW + timedelta(seconds=10), lease_seconds=30)
        outcome = stopped(restored, stop.action)
        settled = core.decide(restored, outcome, now=NOW + timedelta(seconds=12))
        receipt = await reopened.commit(Transaction("settled", state.request_id, settled, Completion(stop.lease, outcome)),
                                        now=NOW + timedelta(seconds=12))
        assert isinstance(receipt, Commit)
        assert taskof(await reopened.load(state.request_id)).retry_at == NOW + timedelta(seconds=17)
        due = core.decide(settled.state, tick(settled.state, command_id="retry-tick"), now=NOW + timedelta(seconds=17))
        assert isinstance(await reopened.commit(Transaction("retry", state.request_id, due), now=NOW + timedelta(seconds=17)), Commit)
        retried, = await reopened.claim("executor", now=NOW + timedelta(seconds=17), lease_seconds=30)
        assert retried.action.action_id == due.actions[0].action_id
        assert taskof(await reopened.load(state.request_id)).attempt_number == 2
        assert taskof(await reopened.load(state.request_id)).deadline is None
    asyncio.run(run())


def test_cancelled_caller_can_resolve_a_commit_that_finished_in_its_thread(store, monkeypatch):
    async def run():
        _, initial = dispatching()
        write = Transaction("uncertain", initial.state.request_id, initial)
        entered, proceed, finished = threading.Event(), threading.Event(), threading.Event()
        original = store._commit

        def delayed(transaction, now):
            entered.set()
            assert proceed.wait(timeout=5)
            try:
                return original(transaction, now)
            finally:
                finished.set()

        monkeypatch.setattr(store, "_commit", delayed)
        job = asyncio.create_task(store.commit(write, now=NOW))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await job
        finally:
            proceed.set()
        assert await asyncio.to_thread(finished.wait, 5)
        monkeypatch.setattr(store, "_commit", original)
        receipt = await store.commit(write, now=NOW + timedelta(seconds=1))
        assert isinstance(receipt, Commit) and receipt.committed_at == NOW
        assert len(await store.claim("executor", now=NOW, lease_seconds=30, limit=10)) == 1
    asyncio.run(run())


def test_committed_database_is_readable_from_an_independent_process(store):
    _, initial = asyncio.run(seed(store))
    script = """import asyncio, sys
from arch.backend.storage.sqlite import SQLiteStorage
async def main():
    store = SQLiteStorage(sys.argv[1])
    state = await store.load(sys.argv[2])
    action = await store.action(sys.argv[2], sys.argv[3])
    print(state.revision, action.state.value)
asyncio.run(main())
"""
    result = subprocess.run([sys.executable, "-c", script, str(store.path), initial.state.request_id,
                             initial.actions[0].action_id], capture_output=True, text=True, timeout=10, check=True)
    assert result.stdout.strip() == "1 pending"


def test_codec_roundtrips_named_timezones_tuples_enums_bytes_and_rejects_unknown_types():
    _, initial = dispatching()
    payload = replace(initial.state.input, content=b"\x00\xff", reference=None)
    folded = datetime(2024, 10, 27, 2, 30, tzinfo=ZoneInfo("Europe/Paris"), fold=1)
    value = (replace(initial.state, input=payload), folded, datetime(2024, 1, 1, tzinfo=ZoneInfo("UTC"), fold=1))
    decoded = codec.loads(codec.dumps(value))
    assert decoded == value and decoded[1].tzinfo.key == "Europe/Paris" and decoded[1].fold == 1
    assert decoded[2].fold == 1
    for invalid in (object(), {"domain": "object"}, datetime(2024, 1, 1), replace(initial.state, revision=True)):
        with pytest.raises(ValueError):
            codec.dumps(invalid)
    for invalid in ('{"format":9,"value":null}', '{"format":1,"format":1,"value":null}',
                    '{"format":1,"value":{"model":"os.system","fields":{}}}'):
        with pytest.raises(ValueError):
            codec.loads(invalid)


def test_corrupt_stored_snapshot_returns_storage_error_instead_of_untyped_models(store):
    _, initial = asyncio.run(seed(store))
    with sqlite3.connect(store.path) as connection:
        connection.execute("UPDATE execution SET body=?", (json.dumps({"format": 99, "value": None}),))
    result = asyncio.run(store.load(initial.state.request_id))
    assert isinstance(result, StorageError) and result.code == "storage.failed"


def test_uninitialized_reads_do_not_create_files_and_unrelated_databases_are_untouched(tmp_path):
    missing = SQLiteStorage(tmp_path / "missing.db")
    assert isinstance(asyncio.run(missing.load("request")), StorageError)
    assert not missing.path.exists()
    unrelated = SQLiteStorage(tmp_path / "other.db")
    with sqlite3.connect(unrelated.path) as connection:
        connection.execute("CREATE TABLE business(value TEXT)")
        connection.execute("INSERT INTO business VALUES('keep')")
    with pytest.raises(ValueError, match="unrelated"):
        asyncio.run(unrelated.initialize())
    with sqlite3.connect(unrelated.path) as connection:
        assert connection.execute("SELECT value FROM business").fetchone()[0] == "keep"
        assert connection.execute("PRAGMA application_id").fetchone()[0] == 0
    with pytest.raises(ValueError):
        SQLiteStorage(":memory:")
