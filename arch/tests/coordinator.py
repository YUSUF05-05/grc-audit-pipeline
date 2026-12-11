"""Runtime coordination with real SQLite and controlled response/race faults."""

from __future__ import annotations

import asyncio
import ast
import inspect
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import get_type_hints

import pytest

from arch.backend.orchestrator.coordinator import Coordinator
from arch.backend.orchestrator.core import OrchestratorCore
from arch.backend.storage.sqlite import SQLiteStorage
from arch.interfaces.coordinator import CoordinatorInterface
from arch.models.api.state import ExecutionState
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.stop import Stop
from arch.models.runtime.result import Coordination
from arch.models.storage.commit import Commit
from arch.models.storage.completion import Completion
from arch.models.storage.conflict import Conflict
from arch.models.storage.error import StorageError
from arch.models.storage.status import ActionState
from arch.models.storage.transaction import Transaction
from arch.tests.cancellation import cancel, stopped
from arch.tests.core import NOW, dispatched, eventof, resultof, starting, taskof
from arch.tests.recovery import tick


@pytest.fixture
def store(tmp_path):
    storage = SQLiteStorage(tmp_path / "coordinator.db")
    asyncio.run(storage.initialize())
    return storage


class Proxy:
    """Test-only port wrapper, with no alternate storage implementation."""
    def __init__(self, source):
        self.source = source
        self.loads, self.writes = [], []

    async def load(self, requestId):
        self.loads.append(requestId)
        return await self.source.load(requestId)

    async def action(self, requestId, actionId):
        return await self.source.action(requestId, actionId)

    async def commit(self, transaction, *, now):
        self.writes.append(transaction)
        return await self.source.commit(transaction, now=now)

    async def claim(self, *args, **kwargs):
        return await self.source.claim(*args, **kwargs)

    async def renew(self, *args, **kwargs):
        return await self.source.renew(*args, **kwargs)

    async def release(self, *args, **kwargs):
        return await self.source.release(*args, **kwargs)


def coordinator(store, *, clock=lambda: NOW, conflict_limit=3):
    return Coordinator(OrchestratorCore("control"), store, clock=clock, conflict_limit=conflict_limit)


async def accepted(store, runtime=None):
    runtime = runtime or coordinator(store)
    initial = await runtime.handle(starting())
    assert initial.status == "committed", initial
    record, = await store.claim("executor", now=NOW, lease_seconds=30)
    outcome = dispatched(initial.decision.state, record.action)
    completion = Completion(record.lease, outcome)
    result = await runtime.complete(completion)
    assert result.status == "committed", result
    return runtime, result.decision.state, completion


def test_handle_commits_core_state_and_pending_actions_but_does_not_execute_them(store):
    async def run():
        spy = Proxy(store)
        runtime = coordinator(spy)
        assert isinstance(runtime, CoordinatorInterface)
        result = await runtime.handle(starting())
        assert result.status == "committed"
        assert result.receipt.revision == result.decision.state.revision == 1
        assert result.error is result.transaction is None
        assert await store.load(result.request_id) == result.decision.state
        assert len(spy.writes) == 1
        for action in result.decision.actions:
            assert (await store.action(result.request_id, action.action_id)).state is ActionState.PENDING
        replay = await runtime.handle(starting())
        assert replay.status == "unchanged" and replay.receipt is None
        assert len(spy.writes) == 1
        with pytest.raises(FrozenInstanceError):
            result.status = "unchanged"
    asyncio.run(run())


def test_core_rejection_and_early_tick_do_not_write_transactions(store):
    async def run():
        spy = Proxy(store)
        runtime = coordinator(spy)
        rejected = await runtime.handle(replace(starting(), workflow=replace(starting().workflow, phases=())))
        assert rejected.status == "rejected" and rejected.error.code == "workflow.invalid"
        assert spy.writes == []
        started = await runtime.handle(starting())
        unchanged = await runtime.handle(tick(started.decision.state))
        assert unchanged.status == "unchanged" and unchanged.error is None
        assert len(spy.writes) == 1
    asyncio.run(run())


def test_complete_atomically_applies_feedback_and_duplicate_evidence_is_unchanged(store):
    async def run():
        spy = Proxy(store)
        runtime, state, completion = await accepted(store, coordinator(spy))
        record = await store.action(state.request_id, completion.lease.action_id)
        assert record.state is ActionState.COMPLETED
        assert record.outcome == completion.outcome
        assert taskof(await store.load(state.request_id)).dispatch_receipt == completion.outcome.receipt
        late = coordinator(spy, clock=lambda: NOW + timedelta(days=1))
        result = await late.complete(completion)
        assert result.status == "unchanged" and result.receipt is None
        assert len(spy.writes) == 2
        conflicting = replace(completion, outcome=replace(completion.outcome, command_id="changed-evidence"))
        rejected = await late.complete(conflicting)
        assert rejected.status == "rejected" and rejected.error.code == "completion.conflict"
        assert len(spy.writes) == 2
        assert await store.load(state.request_id) == state
    asyncio.run(run())


def test_cancel_stop_and_finish_projection_are_coordinated_without_executing_effects(store):
    async def run():
        runtime, state, _ = await accepted(store)
        pending = await runtime.handle(cancel(state))
        assert pending.status == "committed" and isinstance(pending.decision.actions[0], Stop)
        stop, = await store.claim("executor", now=NOW, lease_seconds=30)
        final = await runtime.complete(Completion(stop.lease, stopped(pending.decision.state, stop.action)))
        assert final.status == "committed" and final.decision.state.state is ExecutionState.CANCELLED
        finish, = await store.claim("projector", now=NOW, lease_seconds=30)
        projected = await runtime.complete(Completion(finish.lease))
        assert projected.status == "committed" and projected.decision is None
        assert projected.receipt.revision == final.decision.state.revision
        assert (await store.action(state.request_id, finish.action.action_id)).state is ActionState.COMPLETED
        replay = await runtime.complete(Completion(finish.lease))
        assert replay.status == "unchanged"
    asyncio.run(run())


class LoadBarrier(Proxy):
    def __init__(self, source):
        super().__init__(source)
        self.arrivals, self.ready = 0, asyncio.Event()

    async def load(self, requestId):
        snapshot = await super().load(requestId)
        self.arrivals += 1
        if self.arrivals <= 2:
            if self.arrivals == 2:
                self.ready.set()
            await self.ready.wait()
        return snapshot


def test_concurrent_starts_reload_after_conflict_and_publish_only_one_root_action(store):
    async def run():
        raced = LoadBarrier(store)
        first, second = await asyncio.gather(coordinator(raced).handle(starting()), coordinator(raced).handle(starting()))
        assert sorted([first.status, second.status]) == ["committed", "unchanged"]
        assert first.conflicts + second.conflicts == 1
        assert (await store.load(starting().request_id)).revision == 1
        records = await store.claim("executor", now=NOW, lease_seconds=30, limit=10)
        assert len(records) == 1
    asyncio.run(asyncio.wait_for(run(), 10))


def test_concurrent_observations_redecide_against_latest_snapshot_without_losing_results(store):
    async def run():
        _, state, _ = await accepted(store)
        raced = LoadBarrier(store)
        running = eventof(state, status="running", sequence=1)
        results = await asyncio.gather(coordinator(raced).handle(running), coordinator(raced).handle(resultof(state)))
        assert all(result.status == "committed" for result in results)
        assert sum(result.conflicts for result in results) == 1
        latest = await store.load(state.request_id)
        assert latest.revision == 4
        assert taskof(latest).result is not None and taskof(latest).last_event_sequence == 1
    asyncio.run(asyncio.wait_for(run(), 10))


def test_conflict_recomputation_respects_cancellation_during_dispatch_feedback_commit(store):
    async def run():
        base = coordinator(store)
        initial = await base.handle(starting())
        record, = await store.claim("executor", now=NOW, lease_seconds=30)

        class CancelBeforeCommit(Proxy):
            async def commit(self, transaction, *, now):
                if not self.writes:
                    cancellation = await base.handle(cancel(initial.decision.state))
                    assert cancellation.status == "committed"
                return await super().commit(transaction, now=now)

        proxy = CancelBeforeCommit(store)
        outcome = dispatched(initial.decision.state, record.action)
        result = await coordinator(proxy).complete(Completion(record.lease, outcome))
        assert result.status == "committed" and result.conflicts == 1
        assert len(proxy.writes) == 2
        assert proxy.writes[0].id != proxy.writes[1].id
        assert result.decision.state.cancellation_requested
        assert len(result.decision.actions) == 1 and isinstance(result.decision.actions[0], Stop)
        assert result.decision.actions[0].request_message_id == outcome.receipt.message_id
        assert (await store.action(result.request_id, record.action.action_id)).state is ActionState.COMPLETED
    asyncio.run(run())


def test_conflict_retry_limit_is_bounded_and_grants_no_execution_permission(store):
    async def run():
        class AlwaysConflict(Proxy):
            async def commit(self, transaction, *, now):
                self.writes.append(transaction)
                return Conflict(transaction.id, transaction.request_id, transaction.decision.expected_revision, 1)

        proxy = AlwaysConflict(store)
        result = await coordinator(proxy, conflict_limit=3).handle(starting())
        assert result.status == "rejected" and result.error.code == "revision.contended"
        assert result.conflicts == len(proxy.writes) == len(proxy.loads) == 3
        assert result.error.retryable and result.transaction is None
        assert await store.load(starting().request_id) is None
    asyncio.run(run())


def test_uncertain_write_returns_exact_transaction_and_resume_does_not_redecide(store):
    async def run():
        class FailOnce(Proxy):
            async def commit(self, transaction, *, now):
                if not self.writes:
                    self.writes.append(transaction)
                    return StorageError("storage.unavailable", "Response uncertain", True)
                return await super().commit(transaction, now=now)

        proxy = FailOnce(store)
        runtime = coordinator(proxy)
        pending = await runtime.handle(starting())
        assert pending.status == "pending" and pending.receipt is None
        assert pending.transaction is proxy.writes[0]
        assert await store.load(pending.request_id) is None
        loaded = len(proxy.loads)
        resumed = await runtime.resume(pending.transaction)
        assert resumed.status == "committed"
        assert proxy.writes[1] is pending.transaction
        assert len(proxy.loads) == loaded
        assert resumed.receipt.transaction_id == pending.transaction.id
    asyncio.run(run())


def test_lost_commit_response_replays_original_receipt_even_after_later_state_changes(store):
    async def run():
        class LoseResponse(Proxy):
            async def commit(self, transaction, *, now):
                result = await super().commit(transaction, now=now)
                if len(self.writes) == 1:
                    raise OSError("response lost")
                return result

        proxy = LoseResponse(store)
        runtime = coordinator(proxy)
        pending = await runtime.handle(starting())
        assert pending.status == "pending" and pending.error.code == "storage.uncertain"
        initial = pending.decision.state
        record, = await store.claim("executor", now=NOW, lease_seconds=30)
        completed = await coordinator(store).complete(Completion(record.lease, dispatched(initial, record.action)))
        assert completed.status == "committed"
        resumed = await coordinator(store, clock=lambda: NOW + timedelta(days=1)).resume(pending.transaction)
        assert resumed.status == "committed" and resumed.receipt.revision == 1
        assert await store.load(initial.request_id) == completed.decision.state
        assert (await coordinator(store).handle(starting())).status == "unchanged"
    asyncio.run(run())


def test_lost_completion_response_is_recoverable_from_durable_evidence_after_restart(store):
    async def run():
        initial = await coordinator(store).handle(starting())
        record, = await store.claim("executor", now=NOW, lease_seconds=30)
        completion = Completion(record.lease, dispatched(initial.decision.state, record.action))

        class LoseResponse(Proxy):
            async def commit(self, transaction, *, now):
                await super().commit(transaction, now=now)
                raise OSError("response lost")

        result = await coordinator(LoseResponse(store)).complete(completion)
        assert result.status == "pending"
        recovered = await coordinator(SQLiteStorage(store.path), clock=lambda: NOW + timedelta(days=1)).complete(completion)
        assert recovered.status == "unchanged"
        replay = await coordinator(store).resume(result.transaction)
        assert replay.status == "committed" and replay.receipt.revision == 2
    asyncio.run(run())


def test_resume_known_conflict_does_not_reconstruct_or_retry_an_old_command(store):
    async def run():
        core = OrchestratorCore("control")
        obsolete = Transaction("not-committed", starting().request_id, core.decide(None, starting(), now=NOW))
        await coordinator(store).handle(starting())
        result = await coordinator(store).resume(obsolete)
        assert result.status == "rejected" and result.error.code == "revision.conflict"
        assert result.conflict.actual_revision == 1
        assert result.transaction is None
    asyncio.run(run())


def test_storage_rejections_are_not_retried_or_marked_pending(store):
    async def run():
        class Reject(Proxy):
            async def commit(self, transaction, *, now):
                self.writes.append(transaction)
                return StorageError("transaction.invalid", "Rejected write")

        proxy = Reject(store)
        result = await coordinator(proxy).handle(starting())
        assert result.status == "rejected" and result.error.code == "transaction.invalid"
        assert result.transaction is None and len(proxy.writes) == 1
    asyncio.run(run())


def test_storage_load_failure_prevents_decision_and_commit(store):
    async def run():
        class FailLoad(Proxy):
            async def load(self, requestId):
                return StorageError("storage.unavailable", "Cannot load", True)

        proxy = FailLoad(store)
        result = await coordinator(proxy).handle(starting())
        assert result.status == "rejected" and result.error.code == "storage.unavailable"
        assert result.decision is result.transaction is None and proxy.writes == []
    asyncio.run(run())


def test_fresh_commit_clock_prevents_acknowledgement_after_lease_expires(store):
    async def run():
        initial = await coordinator(store).handle(starting())
        record, = await store.claim("executor", now=NOW, lease_seconds=2)
        times = iter([NOW + timedelta(seconds=1), NOW + timedelta(seconds=1), NOW + timedelta(seconds=3)])
        runtime = coordinator(store, clock=lambda: next(times))
        result = await runtime.complete(Completion(record.lease, dispatched(initial.decision.state, record.action)))
        assert result.status == "rejected" and result.error.code == "lease.lost"
        assert (await store.action(initial.request_id, record.action.action_id)).state is ActionState.CLAIMED
        assert await store.load(initial.request_id) == initial.decision.state
    asyncio.run(run())


def test_cancellation_propagates_and_restart_recognizes_a_commit_before_response(store):
    async def run():
        committed, wait = asyncio.Event(), asyncio.Event()

        class Interrupted(Proxy):
            async def commit(self, transaction, *, now):
                result = await super().commit(transaction, now=now)
                committed.set()
                await wait.wait()
                return result

        task = asyncio.create_task(coordinator(Interrupted(store)).handle(starting()))
        await committed.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        result = await coordinator(store).handle(starting())
        assert result.status == "unchanged"
        assert len(await store.claim("executor", now=NOW, lease_seconds=30, limit=10)) == 1
    asyncio.run(asyncio.wait_for(run(), 10))


@pytest.mark.parametrize("command", [None, object(), Outcome("o", "r", "c", "a", "p", "cancelled"), replace(starting(), request_id="")])
def test_invalid_or_unacknowledged_outcome_commands_never_touch_storage(store, command):
    async def run():
        spy = Proxy(store)
        result = await coordinator(spy).handle(command)
        assert result.status == "rejected" and result.error.code == "command.invalid"
        assert spy.loads == spy.writes == []
    asyncio.run(run())


def test_missing_mismatched_and_expired_completions_are_rejected_without_state_changes(store):
    async def run():
        runtime = coordinator(store)
        assert (await runtime.complete(None)).error.code == "completion.invalid"
        initial = await runtime.handle(starting())
        record, = await store.claim("executor", now=NOW, lease_seconds=30)
        valid = Completion(record.lease, dispatched(initial.decision.state, record.action))
        for malformed in (replace(valid, outcome=None), replace(valid, outcome=replace(valid.outcome, phase_id="other")),
                          replace(valid, outcome=replace(valid.outcome, action_id="other"))):
            result = await runtime.complete(malformed)
            assert result.status == "rejected" and result.error.code == "completion.invalid"
        expired = await coordinator(store, clock=lambda: NOW + timedelta(seconds=30)).complete(valid)
        assert expired.status == "rejected" and expired.error.code == "lease.lost"
        assert await store.load(initial.request_id) == initial.decision.state
    asyncio.run(run())


def test_invalid_clock_and_configuration_fail_without_writes(store):
    async def run():
        spy = Proxy(store)
        result = await coordinator(spy, clock=lambda: datetime(2026, 1, 1)).handle(starting())
        assert result.status == "rejected" and result.error.code == "clock.invalid"
        assert spy.writes == []
    asyncio.run(run())
    for limit in (0, -1, True):
        with pytest.raises(ValueError):
            coordinator(store, conflict_limit=limit)
    with pytest.raises(TypeError):
        Coordinator(object(), store, clock=lambda: NOW)
    with pytest.raises(TypeError):
        Coordinator(OrchestratorCore("control"), object(), clock=lambda: NOW)
    async def asynchronous_clock():
        return NOW
    with pytest.raises(TypeError):
        coordinator(store, clock=asynchronous_clock)


def test_coordinator_sqlite_and_real_workers_complete_one_pipeline_with_durable_evidence(store):
    """Execution is a test harness; the coordinator only commits inputs/feedback."""
    import json

    from arch.models.message.data import Data
    from arch.models.message.metadata import Metadata
    from arch.models.message.state import ComputationState
    from arch.models.orchestrator.observation import Observation
    from arch.models.orchestrator.observe import Observe
    from arch.models.orchestrator.phase import Phase
    from arch.models.orchestrator.policy import Policy
    from arch.models.orchestrator.source import Source
    from arch.models.orchestrator.start import Start
    from arch.models.orchestrator.workflow import Workflow
    from arch.tests.computation import Rules, setup

    async def run():
        communication, unit, _ = setup()
        runtime = Coordinator(OrchestratorCore("orchestrator"), store, clock=lambda: NOW)
        payload = Data(Metadata("input", "input", "NumberInput", "1.0.0", "application/json"), content=b'{"value":4}')
        rules = Data(Metadata("rules", "rules", "Rules", "1.0.0", "application/json"), content=b'{"factor":3}')
        phase = Phase("compute", unit.configuration, Source("submission"), rules, Policy())
        workflow = Workflow("numbers", "1.0.0", "example.multiply", (phase,), ("compute",))
        initial = await runtime.handle(Start("start", "request", "correlation", workflow, payload))
        assert initial.status == "committed"
        dispatch, = await store.claim("executor", now=NOW, lease_seconds=30)
        sent = await communication.send(dispatch.action.target_worker_id, dispatch.action.request, dispatch.action.data)
        accepted = await runtime.complete(Completion(dispatch.lease, Outcome(
            "sent", "request", "correlation", dispatch.action.action_id, "compute", "dispatched", sent,
        )))
        assert accepted.status == "committed"
        await unit.run("compute", "orchestrator", Rules(3))
        for _ in range(3):
            delivery = await communication.recv("orchestrator")
            lifecycle = None
            if delivery.data.meta.kind == "event":
                fields = json.loads(delivery.data.content)
                fields["occurred_at"] = datetime.fromisoformat(fields["occurred_at"])
                lifecycle = ComputationState(**fields)
            observed = await runtime.handle(Observe(delivery.request.message_id, "request", "correlation",
                                                    Observation(delivery, lifecycle)))
            assert observed.status == "committed"
        latest = await SQLiteStorage(store.path).load("request")
        assert latest.state is ExecutionState.COMPLETED
        assert json.loads(latest.tasks[0].result.content) == {"value": 12}
        finish, = await store.claim("projector", now=NOW, lease_seconds=30)
        projected = await runtime.complete(Completion(finish.lease))
        assert projected.status == "committed" and projected.receipt.revision == latest.revision
        assert (await store.action("request", dispatch.action.action_id)).outcome.receipt == sent
        assert (await store.action("request", finish.action.action_id)).state is ActionState.COMPLETED
        for worker in (communication, unit.communication):
            assert worker.worker.stream.requests.empty()
            assert not worker.worker.stream.data.items

    asyncio.run(asyncio.wait_for(run(), 10))


def test_coordinator_port_models_and_implementation_keep_storage_and_workers_injected():
    assert get_type_hints(CoordinatorInterface.handle)["return"] is Coordination
    get_type_hints(Coordination)
    for name in ("handle", "complete", "resume"):
        assert inspect.iscoroutinefunction(getattr(CoordinatorInterface, name))
    path = Path(__file__).resolve().parents[1] / "backend/orchestrator/coordinator.py"
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith(("arch.backend.storage", "arch.backend.worker", "backend.", "sqlite3"))
