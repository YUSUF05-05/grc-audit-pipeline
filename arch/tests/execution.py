"""Dispatcher behavior with real SQLite/coordinator and explicit test effects."""

from __future__ import annotations

import asyncio
import ast
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from arch.backend.orchestrator.coordinator import Coordinator
from arch.backend.orchestrator.core import OrchestratorCore
from arch.backend.orchestrator.dispatcher import Dispatcher
from arch.backend.storage.sqlite import SQLiteStorage
from arch.interfaces.dispatcher import DispatcherInterface
from arch.models.api.state import ExecutionState
from arch.models.dispatcher.configuration import DispatcherConfig
from arch.models.dispatcher.evidence import Evidence
from arch.models.dispatcher.result import Execution
from arch.models.message.receipt import Receipt
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.transfer import Transfer
from arch.models.runtime.result import Coordination
from arch.models.storage.error import StorageError
from arch.models.storage.status import ActionState
from arch.tests.cancellation import cancel
from arch.tests.coordinator import Proxy
from arch.tests.core import NOW, change_phase, eventof, resultof, starting, taskof


@pytest.fixture
def store(tmp_path):
    value = SQLiteStorage(tmp_path / "dispatcher.db")
    asyncio.run(value.initialize())
    return value


def proof(record, state, *, kind=None, error=None, fenced=False, occurred_at=NOW):
    action = record.action
    kind = kind or ("dispatched" if isinstance(action, (Dispatch, Transfer)) else "stopped" if isinstance(action, Stop) else "projected")
    receipt = None
    if kind == "dispatched":
        message = action.request.message_id if isinstance(action, Dispatch) else f"forwarded-{action.action_id}"
        receipt = Receipt(message, state.correlation_id, f"stream-{action.target_worker_id}",
                          action.request.sender_id, action.target_worker_id, action.data.meta.id, "queued", occurred_at)
    return Evidence(record.request_id, action.action_id, record.lease.generation, kind, receipt, error, fenced)


class Provider:
    """Only test effects: confirmations are explicit, no production transport."""
    def __init__(self, execute=None, reconcile=None):
        self.on_execute, self.on_reconcile = execute, reconcile
        self.executed, self.reconciled = [], []

    async def execute(self, record, state):
        self.executed.append(record)
        return await self.on_execute(record, state) if self.on_execute else proof(record, state)

    async def reconcile(self, record, state):
        self.reconciled.append(record)
        return await self.on_reconcile(record, state) if self.on_reconcile else proof(record, state, kind="uncertain")


def runtime(store, clock=lambda: NOW):
    return Coordinator(OrchestratorCore("control"), store, clock=clock)


def dispatcher(store, coordinator, provider, *, clock=lambda: NOW, owner="executor-A", seconds=30):
    return Dispatcher(DispatcherConfig(owner, seconds), store, coordinator, provider, clock=clock)


async def seed(store, command=None, clock=lambda: NOW):
    coordinator = runtime(store, clock)
    result = await coordinator.handle(command or starting())
    assert result.status == "committed", result
    return coordinator, result.decision.state


def test_step_is_idle_without_work_and_delivery_acknowledgement_does_not_finish_computation(store):
    async def run():
        coordinator = runtime(store)
        provider = Provider()
        executor = dispatcher(store, coordinator, provider)
        assert isinstance(executor, DispatcherInterface)
        assert (await executor.step()).status == "idle"
        await coordinator.handle(starting())
        result = await executor.step()
        assert result.status == "completed", result
        assert result.completion.outcome.receipt is result.evidence.receipt
        assert len(provider.executed) == 1 and provider.reconciled == []
        state = await store.load(starting().request_id)
        assert taskof(state).state is TaskState.QUEUED
        assert state.state is ExecutionState.QUEUED
        assert (await store.action(state.request_id, result.record.action.action_id)).state is ActionState.COMPLETED
        assert (await executor.step()).status == "idle"
    asyncio.run(run())


def test_transfer_records_actual_new_delivery_and_preserves_upstream_payload(store):
    async def run():
        coordinator, _ = await seed(store)
        provider = Provider()
        executor = dispatcher(store, coordinator, provider)
        assert (await executor.step()).status == "completed"
        state = await store.load(starting().request_id)
        await coordinator.handle(resultof(state))
        await coordinator.handle(eventof(state))
        result = await executor.step()
        assert result.status == "completed", result
        assert isinstance(result.record.action, Transfer)
        assert result.evidence.receipt.message_id != result.record.action.request.message_id
        latest = await store.load(state.request_id)
        assert taskof(latest, "consume").dispatch_receipt == result.evidence.receipt
        assert result.record.action.data == taskof(latest).result
        assert provider.reconciled == []
    asyncio.run(run())


def test_shutdown_before_publication_reconciles_absence_instead_of_sending(store):
    async def absent(record, state):
        return proof(record, state, kind="absent", fenced=True)

    async def run():
        coordinator, state = await seed(store)
        await coordinator.handle(cancel(state))
        provider = Provider(reconcile=absent)
        executor = dispatcher(store, coordinator, provider)
        result = await executor.step()
        assert result.status == "completed", result
        assert result.completion.outcome.outcome == "cancelled"
        assert provider.executed == [] and len(provider.reconciled) == 1
        assert (await store.load(state.request_id)).state is ExecutionState.CANCELLED
        projected = await executor.step()
        assert projected.status == "completed" and isinstance(projected.record.action, Finish)
        assert projected.completion.outcome is None
    asyncio.run(run())


def test_cancellation_racing_with_publication_reports_real_receipt_and_stops_that_attempt(store):
    async def run():
        coordinator, _ = await seed(store)

        async def execute(record, state):
            if isinstance(record.action, Dispatch):
                cancelled = await coordinator.handle(cancel(state))
                assert cancelled.status == "committed"
            return proof(record, state)

        provider = Provider(execute=execute)
        executor = dispatcher(store, coordinator, provider)
        sent = await executor.step()
        assert sent.status == "completed", sent
        stop = await executor.step()
        assert stop.status == "completed" and isinstance(stop.record.action, Stop)
        assert stop.record.action.request_message_id == sent.evidence.receipt.message_id
        assert (await store.load(starting().request_id)).state is ExecutionState.CANCELLED
        assert (await executor.step()).status == "completed"
    asyncio.run(run())


def test_definitive_fenced_publication_failure_is_acknowledged_and_core_owns_retry_policy(store):
    async def failed(record, state):
        return proof(record, state, kind="failed", error=CoreError("transport.down", "No publication", True), fenced=True)

    async def run():
        command = starting()
        command = replace(command, workflow=change_phase(command.workflow, 0, policy=Policy(2, 5)))
        coordinator, _ = await seed(store, command)
        result = await dispatcher(store, coordinator, Provider(execute=failed)).step()
        assert result.status == "completed", result
        latest = await store.load(command.request_id)
        assert taskof(latest).state is TaskState.RETRY_WAIT
        assert taskof(latest).attempt_number == 1
        assert taskof(latest).retry_at == NOW + timedelta(seconds=5)
        assert result.completion.outcome.error.code == "transport.down"
    asyncio.run(run())


def test_effect_exception_is_uncertain_and_recovery_reconciles_without_sending_again(store):
    async def raised(record, state):
        raise OSError("Response lost after possible send")

    async def reconcile(record, state):
        return proof(record, state)

    async def run():
        coordinator, _ = await seed(store)
        provider = Provider(execute=raised, reconcile=reconcile)
        executor = dispatcher(store, coordinator, provider)
        pending = await executor.step()
        assert pending.status == "pending" and pending.error.code == "effect.uncertain"
        assert pending.completion is None
        assert taskof(await store.load(starting().request_id)).state is TaskState.DISPATCHING
        recovered = await executor.recover(pending)
        assert recovered.status == "completed", recovered
        assert len(provider.executed) == len(provider.reconciled) == 1
    asyncio.run(run())


def test_expired_reclaimed_action_is_never_automatically_executed(store):
    async def reconcile(record, state):
        return proof(record, state)

    async def run():
        clock = {"now": NOW}
        coordinator, _ = await seed(store, clock=lambda: clock["now"])
        await store.claim("old-executor", now=NOW, lease_seconds=10)
        clock["now"] += timedelta(seconds=10)
        provider = Provider(reconcile=reconcile)
        executor = dispatcher(store, coordinator, provider, clock=lambda: clock["now"])
        result = await executor.step()
        assert result.status == "completed", result
        assert result.record.claim_number == 2 and result.record.lease.mode == "reconcile"
        assert provider.executed == [] and len(provider.reconciled) == 1
        assert taskof(await store.load(starting().request_id)).attempt_number == 1
    asyncio.run(run())


def test_confirmed_delivery_with_lost_lease_retains_feedback_identity_across_reconciliation(store):
    async def run():
        clock = {"now": NOW}
        coordinator, _ = await seed(store, clock=lambda: clock["now"])

        async def execute(record, state):
            clock["now"] = NOW + timedelta(seconds=31)
            return proof(record, state)

        async def reconcile(record, state):
            return proof(record, state)

        first = dispatcher(store, coordinator, Provider(execute=execute), clock=lambda: clock["now"])
        pending = await first.step()
        assert pending.status == "pending" and pending.completion is not None
        second_provider = Provider(reconcile=reconcile)
        second = dispatcher(store, coordinator, second_provider, clock=lambda: clock["now"], owner="executor-B")
        recovered = await second.step()
        assert recovered.status == "completed", recovered
        assert recovered.record.claim_number == 2
        assert pending.completion.outcome.command_id == recovered.completion.outcome.command_id
        assert second_provider.executed == []
        stale = await first.recover(pending)
        assert stale.status == "pending" and stale.error.code == "lease.lost"
    asyncio.run(run())


def test_slow_effect_renews_lease_and_acknowledges_with_current_snapshot(store):
    async def run():
        gate = asyncio.Event()

        class Renewal(Proxy):
            def __init__(self, source):
                super().__init__(source)
                self.renewals = 0

            async def renew(self, *args, **kwargs):
                result = await super().renew(*args, **kwargs)
                self.renewals += 1
                if self.renewals >= 3:
                    gate.set()
                return result

        def clock():
            return datetime.now(timezone.utc)

        coordinator, _ = await seed(store, clock=clock)
        proxy = Renewal(store)

        async def execute(record, state):
            await gate.wait()
            return proof(record, state, occurred_at=clock())

        result = await dispatcher(proxy, coordinator, Provider(execute=execute), clock=clock, seconds=0.6).step()
        assert result.status == "completed", result
        assert proxy.renewals >= 3
        assert result.record.lease.expires_at > result.record.lease.acquired_at + timedelta(seconds=0.6)
        assert result.completion.lease == result.record.lease
    asyncio.run(asyncio.wait_for(run(), 5))


def test_heartbeat_failure_cancels_waiter_without_claiming_failed_or_stopped_effect(store):
    async def run():
        entered = asyncio.Event()

        class Lost(Proxy):
            def __init__(self, source):
                super().__init__(source)
                self.renewals = 0

            async def renew(self, *args, **kwargs):
                self.renewals += 1
                if self.renewals >= 2:
                    return StorageError("lease.lost", "Ownership no longer confirmed")
                return await super().renew(*args, **kwargs)

        async def execute(record, state):
            entered.set()
            await asyncio.Event().wait()

        coordinator, _ = await seed(store)
        result = await dispatcher(Lost(store), coordinator, Provider(execute=execute), seconds=0.12).step()
        assert entered.is_set()
        assert result.status == "pending" and result.error.code == "lease.lost"
        assert result.completion is None
        assert taskof(await store.load(starting().request_id)).state is TaskState.DISPATCHING
    asyncio.run(asyncio.wait_for(run(), 5))


def test_lost_ack_response_is_replayed_before_rejecting_an_expired_foreign_lease(store):
    async def run():
        class LostResponse(Proxy):
            async def commit(self, transaction, *, now):
                result = await super().commit(transaction, now=now)
                if transaction.completion is not None:
                    raise OSError("Response lost")
                return result

        await seed(store)
        coordinator = runtime(LostResponse(store))
        provider = Provider()
        pending = await dispatcher(store, coordinator, provider).step()
        assert pending.status == "pending" and pending.coordination.transaction is not None
        assert (await store.action(pending.record.request_id, pending.record.action.action_id)).state is ActionState.COMPLETED
        recovery_provider = Provider()
        recovery = dispatcher(store, runtime(store, clock=lambda: NOW + timedelta(days=1)), recovery_provider,
                              clock=lambda: NOW + timedelta(days=1), owner="different-executor")
        result = await recovery.recover(pending)
        assert result.status == "completed", result
        assert recovery_provider.executed == recovery_provider.reconciled == []
        assert len(provider.executed) == 1
    asyncio.run(run())


def test_uncertain_uncommitted_ack_conflict_recomputes_same_feedback_after_cancellation(store):
    async def run():
        class Unavailable(Proxy):
            async def commit(self, transaction, *, now):
                if transaction.completion is not None and not self.writes:
                    self.writes.append(transaction)
                    return StorageError("storage.unavailable", "Response uncertain", True)
                return await super().commit(transaction, now=now)

        base, state = await seed(store)
        provider = Provider()
        executor = dispatcher(store, runtime(Unavailable(store)), provider)
        pending = await executor.step()
        assert pending.status == "pending" and pending.coordination.transaction is not None
        await base.handle(cancel(state))
        recovered = await executor.recover(pending)
        assert recovered.status == "completed", recovered
        assert len(provider.executed) == 1 and provider.reconciled == []
        assert recovered.completion.outcome == pending.completion.outcome
        latest = await store.load(state.request_id)
        assert taskof(latest).state is TaskState.CANCELLING
        assert taskof(latest).dispatch_receipt == pending.evidence.receipt
    asyncio.run(run())


def test_false_unchanged_acknowledgement_does_not_report_action_completed(store):
    async def run():
        base, _ = await seed(store)

        class CoordinatorProxy:
            async def handle(self, command):
                return await base.handle(command)

            async def complete(self, completion):
                return Coordination("unchanged", completion.lease.request_id)

            async def resume(self, transaction):
                return await base.resume(transaction)

        result = await dispatcher(store, CoordinatorProxy(), Provider()).step()
        assert result.status == "pending" and result.error.code == "ack.pending"
        assert (await store.action(result.record.request_id, result.record.action.action_id)).state is ActionState.CLAIMED
    asyncio.run(run())


@pytest.mark.parametrize("change", [
    lambda value: replace(value, request_id="other-request"),
    lambda value: replace(value, generation=True),
    lambda value: replace(value, action_id="other-action"),
    lambda value: replace(value, kind="projected", receipt=None),
    lambda value: replace(value, receipt=replace(value.receipt, message_id="other-message")),
    lambda value: replace(value, receipt=replace(value.receipt, data_id="other-data")),
    lambda value: replace(value, kind="absent", receipt=None, fenced=False),
    lambda value: replace(value, kind="failed", receipt=None, error=CoreError("transport.failed", "Unknown publication")),
])
def test_invalid_evidence_never_acknowledges_or_advances_computation(store, change):
    async def execute(record, state):
        return change(proof(record, state))

    async def run():
        coordinator, _ = await seed(store)
        result = await dispatcher(store, coordinator, Provider(execute=execute)).step()
        assert result.status == "pending" and result.error.code == "evidence.invalid"
        assert result.completion is None
        assert taskof(await store.load(starting().request_id)).state is TaskState.DISPATCHING
        assert (await store.action(result.record.request_id, result.record.action.action_id)).state is ActionState.CLAIMED
    asyncio.run(run())


def test_fenced_absence_releases_for_later_execution_without_spending_computation_attempt(store):
    async def absent(record, state):
        return proof(record, state, kind="absent", fenced=True)

    async def run():
        time = {"now": NOW}
        clock = lambda: time["now"]
        coordinator, _ = await seed(store, clock=clock)
        await store.claim("old", now=NOW, lease_seconds=1)
        time["now"] += timedelta(seconds=1)
        provider = Provider(reconcile=absent)
        executor = dispatcher(store, coordinator, provider, clock=clock)
        released = await executor.step()
        assert released.status == "released", released
        assert released.record.claim_number == 2 and released.record.lease is None
        completed = await executor.step()
        assert completed.status == "completed" and completed.record.claim_number == 3
        assert len(provider.executed) == len(provider.reconciled) == 1
        assert taskof(await store.load(starting().request_id)).attempt_number == 1
    asyncio.run(run())


def test_lost_release_response_is_resolved_without_reexecuting_or_reconciling_effect(store):
    async def absent(record, state):
        return proof(record, state, kind="absent", fenced=True)

    async def run():
        class LoseRelease(Proxy):
            async def release(self, *args, **kwargs):
                await super().release(*args, **kwargs)
                raise OSError("Response lost")

        coordinator, _ = await seed(store)
        provider = Provider(execute=absent)
        executor = dispatcher(LoseRelease(store), coordinator, provider)
        pending = await executor.step()
        assert pending.status == "pending" and pending.error.code == "release.uncertain"
        recovered = await executor.recover(pending)
        assert recovered.status == "released"
        assert len(provider.executed) == 1 and provider.reconciled == []
    asyncio.run(run())


def test_failed_stop_reports_stop_error_without_failing_or_retrying_live_computation(store):
    async def run():
        coordinator, _ = await seed(store)
        executor = dispatcher(store, coordinator, Provider())
        await executor.step()
        state = await store.load(starting().request_id)
        await coordinator.handle(cancel(state))

        async def failed(record, snapshot):
            return proof(record, snapshot, kind="failed", error=CoreError("stop.unavailable", "Still running"))

        result = await dispatcher(store, coordinator, Provider(execute=failed)).step()
        assert result.status == "completed", result
        latest = await store.load(state.request_id)
        assert taskof(latest).state is TaskState.CANCELLING
        assert taskof(latest).stop_error.code == "stop.unavailable"
        assert taskof(latest).attempt_number == 1
    asyncio.run(run())


def test_failed_fenced_finish_is_released_without_inventing_phase_outcome(store):
    async def run():
        coordinator, _ = await seed(store)
        executor = dispatcher(store, coordinator, Provider())
        await executor.step()
        state = await store.load(starting().request_id)
        await coordinator.handle(cancel(state))
        await executor.step()

        async def failed(record, snapshot):
            return proof(record, snapshot, kind="failed", error=CoreError("projection.failed", "No projection"), fenced=True)

        result = await dispatcher(store, coordinator, Provider(execute=failed)).step()
        assert result.status == "released", result
        assert result.completion is None
        assert (await store.action(state.request_id, result.record.action.action_id)).outcome is None
        assert (await store.load(state.request_id)).state is ExecutionState.CANCELLED
    asyncio.run(run())


def test_cancelling_dispatcher_waiter_propagates_without_releasing_unknown_effect(store):
    async def run():
        entered = asyncio.Event()

        async def blocked(record, state):
            entered.set()
            await asyncio.Event().wait()

        coordinator, state = await seed(store)
        executor = dispatcher(store, coordinator, Provider(execute=blocked))
        task = asyncio.create_task(executor.step())
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        state = await store.load(state.request_id)
        record = await store.action(state.request_id, taskof(state).dispatch_action_id)
        assert record.state is ActionState.CLAIMED
        assert taskof(state).state is TaskState.DISPATCHING
    asyncio.run(asyncio.wait_for(run(), 5))


def test_configuration_and_invalid_clock_cannot_trigger_effects(store):
    async def run():
        coordinator, _ = await seed(store)
        provider = Provider()
        result = await dispatcher(store, coordinator, provider, clock=lambda: datetime(2026, 1, 1)).step()
        assert result.status == "rejected" and result.error.code == "clock.invalid"
        assert provider.executed == provider.reconciled == []
        executor = dispatcher(store, coordinator, provider)
        assert (await executor.recover(Execution("idle"))).status == "rejected"
    asyncio.run(run())
    for value in (0, -1, True, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            dispatcher(store, runtime(store), Provider(), seconds=value)


def test_confirmed_evidence_survives_read_failure_without_repeating_effect_or_reconciliation(store):
    async def run():
        class FailRead(Proxy):
            fail = False

            async def load(self, requestId):
                if self.fail:
                    self.fail = False
                    return StorageError("storage.unavailable", "Read response lost", True)
                return await super().load(requestId)

        coordinator, _ = await seed(store)
        proxy = FailRead(store)

        async def execute(record, state):
            proxy.fail = True
            return proof(record, state)

        provider = Provider(execute=execute)
        executor = dispatcher(proxy, coordinator, provider)
        pending = await executor.step()
        assert pending.status == "pending" and pending.evidence.kind == "dispatched"
        assert pending.completion is None
        result = await executor.recover(pending)
        assert result.status == "completed", result
        assert len(provider.executed) == 1 and provider.reconciled == []
    asyncio.run(run())


def test_dispatcher_sqlite_and_real_workers_execute_send_transfer_and_finish(store):
    """A test provider uses actual communication; the test drives unit lifecycles."""
    import json

    from arch.backend.worker.computation import ComputationWorker
    from arch.backend.worker.generic import GenericWorker
    from arch.models.message.data import Data
    from arch.models.message.metadata import Metadata
    from arch.models.message.state import ComputationState
    from arch.models.orchestrator.observation import Observation
    from arch.models.orchestrator.observe import Observe
    from arch.models.orchestrator.phase import Phase
    from arch.models.orchestrator.source import Source
    from arch.models.orchestrator.start import Start
    from arch.models.orchestrator.workflow import Workflow
    from arch.models.worker.computation import Computation
    from arch.models.worker.generic import Worker
    from arch.tests.computation import Multiply, NumberCodec, NumberInput, Result, Rules
    from arch.tests.worker import stream

    async def run():
        control, first, second = stream("control"), stream("first"), stream("second")
        communication = GenericWorker(Worker("control", control), {"first": first, "second": second})
        units = []
        for worker_id, own_stream, input_type in (("first", first, NumberInput), ("second", second, Result)):
            port = GenericWorker(Worker(worker_id, own_stream), {"control": control})
            configuration = Computation(worker_id, "example.multiply", "1.0.0", input_type.__name__, "1.0.0", "Result", "1.0.0")
            units.append(ComputationWorker(configuration, port, Multiply(), NumberCodec(),
                                           input_type=input_type, rules_type=Rules, output_type=Result))
        rules = Data(Metadata("rules", "rules", "Rules", "1.0.0", "application/json"), content=b'{"factor":3}')
        secondrules = replace(rules, meta=replace(rules.meta, id="rules-second"), content=b'{"factor":5}')
        phases = (Phase("first", units[0].configuration, Source("submission"), rules, Policy()),
                  Phase("second", units[1].configuration, Source("phase", "first"), secondrules, Policy(), dependencies=("first",)))
        workflow = Workflow("numbers", "1.0.0", "example.multiply", phases, ("second",))
        payload = Data(Metadata("input", "input", "NumberInput", "1.0.0", "application/json"), content=b'{"value":4}')
        coordinator = runtime(store)
        projected = []

        async def execute(record, state):
            action = record.action
            if isinstance(action, (Dispatch, Transfer)):
                operation = communication.transfer if isinstance(action, Transfer) else communication.send
                receipt = await operation(action.target_worker_id, action.request, action.data)
                return Evidence(record.request_id, action.action_id, record.claim_number, "dispatched", receipt)
            assert isinstance(action, Finish)
            projected.append(action.outputs)
            return proof(record, state)

        provider = Provider(execute=execute)
        executor = dispatcher(store, coordinator, provider)
        initial = await coordinator.handle(Start("start", "request", "correlation", workflow, payload))
        assert initial.status == "committed"
        for unit, factor in zip(units, (3, 5)):
            delivered = await executor.step()
            assert delivered.status == "completed", delivered
            if isinstance(delivered.record.action, Transfer):
                assert delivered.evidence.receipt.message_id != delivered.record.action.request.message_id
            await unit.run(unit.configuration.worker_id, "control", Rules(factor))
            for _ in range(3):
                delivery = await communication.recv("control")
                lifecycle = None
                if delivery.data.meta.kind == "event":
                    fields = json.loads(delivery.data.content)
                    fields["occurred_at"] = datetime.fromisoformat(fields["occurred_at"])
                    lifecycle = ComputationState(**fields)
                observed = await coordinator.handle(Observe(delivery.request.message_id, "request", "correlation", Observation(delivery, lifecycle)))
                assert observed.status == "committed", observed
        finished = await executor.step()
        assert finished.status == "completed" and finished.completion.outcome is None
        assert json.loads(projected[0][0].content) == {"value": 60}
        assert (await SQLiteStorage(store.path).load("request")).state is ExecutionState.COMPLETED
        assert (await executor.step()).status == "idle"
        assert len(provider.executed) == 3 and provider.reconciled == []
        for assigned in (control, first, second):
            assert assigned.requests.empty() and not assigned.data.items
    asyncio.run(asyncio.wait_for(run(), 10))


def test_dispatcher_implementation_uses_ports_without_importing_concrete_worker_or_storage():
    path = Path(__file__).resolve().parents[1] / "backend/orchestrator/dispatcher.py"
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith(("arch.backend.storage", "arch.backend.worker", "backend.", "sqlite3"))
