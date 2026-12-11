"""Local supervisor/runner behavior using actual queues and computation workers."""

from __future__ import annotations

import asyncio
import json
import threading
from dataclasses import replace

import pytest

from arch.backend.orchestrator.runner import ComputationRunner
from arch.backend.orchestrator.supervisor import Supervisor
from arch.interfaces.runner import RunnerInterface
from arch.interfaces.supervisor import SupervisorInterface
from arch.models.message.data import Data
from arch.models.message.metadata import Metadata
from arch.models.message.request import Request
from arch.models.supervisor.attempt import Attempt
from arch.models.supervisor.binding import Binding
from arch.models.supervisor.error import SupervisorError
from arch.models.supervisor.registration import Registration
from arch.models.supervisor.state import WorkerState
from arch.tests.computation import Multiply, NumberCodec, NumberInput, Result, Rules, setup


def message(identifier="message-A", value=4, factor=3):
    data = Data(Metadata(f"data-{identifier}", "input", "NumberInput", "1.0.0", "application/json"),
                content=json.dumps({"value": value}).encode())
    request = Request(identifier, f"correlation-{identifier}", "example.multiply", "orchestrator", "compute", data.meta.id)
    rules = Data(Metadata(f"rules-{identifier}", "rules", "Rules", "1.0.0", "application/json"),
                 content=json.dumps({"factor": factor}).encode())
    return request, data, Binding(f"execution-{identifier}", f"action-{identifier}", request, rules)


async def registered(processor=None, codec=None, factory_override=None):
    control, unit, _ = setup(processor=processor, codec=codec)
    registration = Registration(unit.configuration, "orchestrator", "Rules", "1.0.0")
    supervisor = Supervisor()
    calls = []

    def factory():
        calls.append(1)
        return ComputationRunner(registration, unit)

    selected = factory_override or factory
    result = await supervisor.register(registration, unit.communication, selected)
    assert result == registration
    return supervisor, control, unit, registration, selected, calls


async def wait_attempt(supervisor, identifier, *, state=None, quiescent=None):
    async def wait():
        while True:
            report = await supervisor.attempt("compute", identifier)
            if isinstance(report, Attempt) and (state is None or report.state == state) and (quiescent is None or report.quiescent is quiescent):
                return report
            await asyncio.sleep(0.001)
    return await asyncio.wait_for(wait(), 5)


async def wait_idle(supervisor):
    async def wait():
        while True:
            status = await supervisor.status("compute")
            if status.state is WorkerState.IDLE and status.active_message_id is None:
                return status
            await asyncio.sleep(0.001)
    return await asyncio.wait_for(wait(), 5)


async def publish(supervisor, control, identifier="message-A", value=4, factor=3, *, bind=True):
    request, data, binding = message(identifier, value, factor)
    if bind:
        assert await supervisor.bind(binding) == binding
    await control.send("compute", request, data)
    return request, binding


def test_registration_and_binding_are_lazy_and_ensure_shares_one_instance():
    async def run():
        supervisor, control, unit, registration, factory, calls = await registered()
        try:
            assert isinstance(supervisor, SupervisorInterface)
            assert (await supervisor.status("compute")).state is WorkerState.REGISTERED
            assert await supervisor.register(registration, unit.communication, factory) == registration
            _, _, binding = message()
            assert await supervisor.bind(binding) == binding
            assert calls == [] and unit.processor.calls == []
            statuses = await asyncio.gather(*(supervisor.ensure("compute") for _ in range(12)))
            assert len(calls) == 1
            assert len({status.instance_id for status in statuses}) == 1
            assert all(status.state is WorkerState.IDLE for status in statuses)
            assert (await supervisor.ensure("compute")).instance_id == statuses[0].instance_id
            assert len(calls) == 1
        finally:
            await supervisor.close()
        assert (await supervisor.status("compute")).state is WorkerState.STOPPED
    asyncio.run(run())


def test_async_factory_is_shared_and_cancelled_start_waiter_does_not_cancel_startup():
    async def run():
        control, unit, _ = setup()
        registration = Registration(unit.configuration, "orchestrator", "Rules", "1.0.0")
        supervisor, entered, release, calls = Supervisor(), asyncio.Event(), asyncio.Event(), []

        async def factory():
            calls.append(1)
            entered.set()
            await release.wait()
            return ComputationRunner(registration, unit)

        await supervisor.register(registration, unit.communication, factory)
        waiter = asyncio.create_task(supervisor.ensure("compute"))
        try:
            await entered.wait()
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert (await supervisor.status("compute")).state is WorkerState.STARTING
            other = asyncio.create_task(supervisor.ensure("compute"))
            release.set()
            assert (await other).state is WorkerState.IDLE
            assert calls == [1]
        finally:
            release.set()
            await supervisor.close()
    asyncio.run(asyncio.wait_for(run(), 5))


def test_backlog_uses_each_delivery_rules_and_returns_to_same_idle_instance():
    async def run():
        supervisor, control, unit, _, _, calls = await registered()
        try:
            await publish(supervisor, control, "first", 4, 2)
            await publish(supervisor, control, "second", 5, 7)
            status = await supervisor.ensure("compute")
            first = await wait_attempt(supervisor, "first", quiescent=True)
            second = await wait_attempt(supervisor, "second", quiescent=True)
            idle = await wait_idle(supervisor)
            assert first.state == second.state == "completed"
            assert first.instance_id == second.instance_id == idle.instance_id == status.instance_id
            assert calls == [1]
            assert unit.processor.calls == [(NumberInput(4), Rules(2)), (NumberInput(5), Rules(7))]
            deliveries = [await control.recv("orchestrator") for _ in range(6)]
            assert [json.loads(item.data.content)["value"] for item in deliveries if item.data.meta.kind == "result"] == [8, 35]
            assert unit.communication.worker.stream.requests.empty()
            assert not unit.communication.worker.stream.data.items
        finally:
            await supervisor.close()
    asyncio.run(run())


def test_runner_handoff_consumes_no_second_input_and_duplicate_run_does_not_publish_twice():
    async def run():
        control, unit, _ = setup()
        registration = Registration(unit.configuration, "orchestrator", "Rules", "1.0.0")
        runner = ComputationRunner(registration, unit)
        assert isinstance(runner, RunnerInterface)
        request, data, binding = message()
        await control.send("compute", request, data)
        delivery = await unit.communication.recv("compute")
        original = unit.communication
        report = await runner.run(delivery, binding)
        assert report.state == "completed" and report.quiescent
        assert await runner.inspect(request.message_id) == report
        assert await runner.run(delivery, binding) == report
        assert unit.communication is original
        assert unit.processor.calls == [(NumberInput(4), Rules(3))]
        assert control.worker.stream.requests.qsize() == 3
        assert unit.communication.worker.stream.requests.empty()
        conflicting = replace(binding, action_id="different-action")
        denied = await runner.run(delivery, conflicting)
        assert denied.state == "unknown" and not denied.quiescent and denied.error.code == "attempt.conflict"
        assert await runner.inspect(request.message_id) == report
    asyncio.run(run())


def test_unbound_input_waits_without_processing_and_late_binding_unblocks_it():
    async def run():
        supervisor, control, unit, _, _, _ = await registered()
        try:
            await supervisor.ensure("compute")
            request, binding = await publish(supervisor, control, bind=False)
            waiting = await wait_attempt(supervisor, request.message_id, state="waiting")
            assert not waiting.quiescent and unit.processor.calls == []
            assert control.worker.stream.requests.empty()
            assert await supervisor.bind(binding) == binding
            report = await wait_attempt(supervisor, request.message_id, quiescent=True)
            assert report.state == "completed"
            assert unit.processor.calls == [(NumberInput(4), Rules(3))]
        finally:
            await supervisor.close()
    asyncio.run(run())


def test_stop_known_waiting_delivery_does_not_start_worker_and_late_input_stays_cancelled():
    async def run():
        supervisor, control, unit, _, _, calls = await registered()
        try:
            request, data, binding = message()
            await supervisor.bind(binding)
            stopped = await supervisor.stop("compute", request.message_id)
            assert stopped.state == "cancelled" and stopped.quiescent
            assert stopped.instance_id is None and calls == []
            assert await supervisor.stop("compute", request.message_id) == stopped
            assert (await supervisor.status("compute")).state is WorkerState.REGISTERED
            await supervisor.ensure("compute")
            await control.send("compute", request, data)
            await asyncio.sleep(0.02)
            assert unit.processor.calls == [] and control.worker.stream.requests.empty()
            assert (await supervisor.attempt("compute", request.message_id)).quiescent
        finally:
            await supervisor.close()
    asyncio.run(run())


def test_unknown_stop_and_observation_never_awaken_worker_or_claim_quiescence():
    async def run():
        supervisor, _, _, _, _, calls = await registered()
        try:
            assert await supervisor.status("missing") is None
            assert await supervisor.attempt("compute", "unknown") is None
            unknown = await supervisor.stop("compute", "unknown")
            assert unknown.state == "unknown" and not unknown.quiescent
            assert isinstance(await supervisor.stop("missing", "unknown"), SupervisorError)
            assert calls == []
        finally:
            await supervisor.close()
    asyncio.run(run())


def test_async_stop_awaits_cleanup_and_does_not_publish_late_result():
    async def run():
        entered, exited = asyncio.Event(), asyncio.Event()

        class Waiting:
            async def process(self, value, rules):
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    exited.set()
                return Result(value.value * rules.factor)

        supervisor, control, _, _, _, _ = await registered(processor=Waiting())
        try:
            await publish(supervisor, control)
            await supervisor.ensure("compute")
            await entered.wait()
            requested = await supervisor.stop("compute", "message-A")
            assert requested.state == "cancelling" and not requested.quiescent
            report = await wait_attempt(supervisor, "message-A", quiescent=True)
            assert report.state == "cancelled" and exited.is_set()
            assert control.worker.stream.requests.qsize() == 1
            started = await control.recv("orchestrator")
            assert json.loads(started.data.content)["state"] == "running"
            assert await supervisor.stop("compute", "message-A") == report
            assert (await wait_idle(supervisor)).instance_id == report.instance_id
        finally:
            await supervisor.close()
    asyncio.run(asyncio.wait_for(run(), 5))


def test_sync_thread_cancellation_is_not_quiescent_until_real_work_returns_and_backlog_survives():
    async def run():
        entered, release = threading.Event(), threading.Event()

        class Blocking:
            def process(self, value, rules):
                if value.value == 1:
                    entered.set()
                    assert release.wait(timeout=5)
                return Result(value.value * rules.factor)

        supervisor, control, _, _, _, calls = await registered(processor=Blocking())
        try:
            await publish(supervisor, control, "slow", 1, 3)
            await publish(supervisor, control, "next", 4, 5)
            original = await supervisor.ensure("compute")
            assert await asyncio.to_thread(entered.wait, 2)
            report = await supervisor.stop("compute", "slow")
            assert report.state == "cancelling" and not report.quiescent
            assert not (await supervisor.attempt("compute", "slow")).quiescent
            assert (await supervisor.status("compute")).active_message_id == "slow"
            assert (await supervisor.attempt("compute", "next")).state == "waiting"
            release.set()
            assert (await wait_attempt(supervisor, "slow", quiescent=True)).state == "cancelled"
            assert (await wait_attempt(supervisor, "next", quiescent=True)).state == "completed"
            idle = await wait_idle(supervisor)
            assert calls == [1] and idle.instance_id == original.instance_id
            deliveries = [await control.recv("orchestrator") for _ in range(4)]
            results = [item for item in deliveries if item.data.meta.kind == "result"]
            assert len(results) == 1 and results[0].request.parent_id == "next"
            assert json.loads(results[0].data.content) == {"value": 20}
        finally:
            release.set()
            await supervisor.close()
    asyncio.run(asyncio.wait_for(run(), 8))


def test_cancelled_runner_waiter_does_not_destroy_owned_attempt_tracking():
    async def run():
        entered = asyncio.Event()

        class Waiting:
            async def process(self, value, rules):
                entered.set()
                await asyncio.Event().wait()

        control, unit, _ = setup(processor=Waiting())
        registration = Registration(unit.configuration, "orchestrator", "Rules", "1.0.0")
        runner = ComputationRunner(registration, unit)
        request, data, binding = message()
        await control.send("compute", request, data)
        delivery = await unit.communication.recv("compute")
        waiter = asyncio.create_task(runner.run(delivery, binding))
        await entered.wait()
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert not (await runner.inspect(request.message_id)).quiescent
        await runner.cancel(request.message_id)
        async def settled():
            while not (await runner.inspect(request.message_id)).quiescent:
                await asyncio.sleep(0.001)
        await asyncio.wait_for(settled(), 3)
        assert (await runner.inspect(request.message_id)).state == "cancelled"
        assert control.worker.stream.requests.qsize() == 1
    asyncio.run(asyncio.wait_for(run(), 5))


def test_rule_decode_failure_reports_input_failure_without_running_algorithm():
    class WrongRules(NumberCodec):
        def decode(self, data, expected):
            return Result(1) if expected is Rules else super().decode(data, expected)

    async def run():
        supervisor, control, unit, _, _, _ = await registered(codec=WrongRules())
        try:
            await publish(supervisor, control)
            await supervisor.ensure("compute")
            report = await wait_attempt(supervisor, "message-A", quiescent=True)
            assert report.state == "failed" and unit.processor.calls == []
            failed = json.loads((await control.recv("orchestrator")).data.content)
            assert failed["state"] == "failed" and failed["phase"] == "input" and failed["sequence"] == 1
            assert (await wait_idle(supervisor)).state is WorkerState.IDLE
        finally:
            await supervisor.close()
    asyncio.run(run())


def test_unit_failure_is_per_attempt_and_worker_continues_next_queued_input():
    class Sometimes:
        def process(self, value, rules):
            if value.value == 0:
                raise ValueError("Unit-owned failure")
            return Result(value.value * rules.factor)

    async def run():
        supervisor, control, _, _, _, calls = await registered(processor=Sometimes())
        try:
            await publish(supervisor, control, "bad", 0)
            await publish(supervisor, control, "good", 4)
            await supervisor.ensure("compute")
            assert (await wait_attempt(supervisor, "bad", quiescent=True)).state == "failed"
            assert (await wait_attempt(supervisor, "good", quiescent=True)).state == "completed"
            assert calls == [1] and (await wait_idle(supervisor)).state is WorkerState.IDLE
        finally:
            await supervisor.close()
    asyncio.run(run())


def test_conflicting_registration_or_binding_cannot_replace_existing_context():
    async def run():
        supervisor, _, unit, registration, factory, calls = await registered()
        try:
            assert (await supervisor.register(replace(registration, rules_version="2.0.0"), unit.communication, factory)).code == "registration.conflict"
            assert (await supervisor.register(registration, unit.communication, lambda: None)).code == "registration.conflict"
            _, _, binding = message()
            assert await supervisor.bind(binding) == binding
            assert await supervisor.bind(binding) == binding
            assert (await supervisor.bind(replace(binding, action_id="other-action"))).code == "binding.conflict"
            wrong = replace(binding, request=replace(binding.request, message_id="wrong-rules"),
                            rules=replace(binding.rules, meta=replace(binding.rules.meta, version="2.0.0")))
            assert (await supervisor.bind(wrong)).code == "binding.invalid"
            assert calls == []
        finally:
            await supervisor.close()
    asyncio.run(run())


def test_invalid_startup_fails_once_without_automatic_replacement():
    async def run():
        calls = []

        def broken():
            calls.append(1)
            raise RuntimeError("Factory failed")

        supervisor, _, _, _, _, _ = await registered(factory_override=broken)
        try:
            first = await supervisor.ensure("compute")
            assert isinstance(first, SupervisorError) and first.code == "startup.failed"
            assert await supervisor.ensure("compute") == first
            assert calls == [1] and (await supervisor.status("compute")).state is WorkerState.FAILED
        finally:
            await supervisor.close()
    asyncio.run(run())


def test_close_joins_active_async_work_and_rejects_later_startup():
    async def run():
        entered, exited = asyncio.Event(), asyncio.Event()

        class Waiting:
            async def process(self, value, rules):
                entered.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    exited.set()

        supervisor, control, _, _, _, _ = await registered(processor=Waiting())
        await publish(supervisor, control)
        await supervisor.ensure("compute")
        await entered.wait()
        result = await supervisor.close()
        assert type(result) is tuple and result[0].state is WorkerState.STOPPED
        assert exited.is_set()
        assert (await supervisor.attempt("compute", "message-A")).quiescent
        assert (await supervisor.ensure("compute")).code == "supervisor.closed"
        assert control.worker.stream.requests.qsize() == 1
    asyncio.run(asyncio.wait_for(run(), 5))


def test_supervisor_runner_dispatcher_and_sqlite_complete_a_real_two_unit_pipeline(tmp_path):
    from arch.backend.orchestrator.coordinator import Coordinator
    from arch.backend.orchestrator.core import OrchestratorCore
    from arch.backend.orchestrator.dispatcher import Dispatcher
    from arch.backend.storage.sqlite import SQLiteStorage
    from arch.backend.worker.computation import ComputationWorker
    from arch.backend.worker.generic import GenericWorker
    from arch.models.api.state import ExecutionState
    from arch.models.dispatcher.configuration import DispatcherConfig
    from arch.models.dispatcher.evidence import Evidence
    from arch.models.message.state import ComputationState
    from arch.models.orchestrator.dispatch import Dispatch
    from arch.models.orchestrator.finish import Finish
    from arch.models.orchestrator.observation import Observation
    from arch.models.orchestrator.observe import Observe
    from arch.models.orchestrator.phase import Phase
    from arch.models.orchestrator.policy import Policy
    from arch.models.orchestrator.source import Source
    from arch.models.orchestrator.start import Start
    from arch.models.orchestrator.transfer import Transfer
    from arch.models.orchestrator.workflow import Workflow
    from arch.models.worker.computation import Computation
    from arch.models.worker.generic import Worker
    from arch.tests.core import NOW
    from arch.tests.worker import stream
    from datetime import datetime

    async def run():
        store = SQLiteStorage(tmp_path / "pipeline.db")
        await store.initialize()
        supervisor = Supervisor()
        control, first, second = stream("control"), stream("first"), stream("second")
        communication = GenericWorker(Worker("control", control), {"first": first, "second": second})
        phases, factories, projections = [], [], []
        for worker_id, own_stream, input_type, factor in (("first", first, NumberInput, 3), ("second", second, Result, 5)):
            port = GenericWorker(Worker(worker_id, own_stream), {"control": control})
            configuration = Computation(worker_id, "example.multiply", "1.0.0", input_type.__name__, "1.0.0", "Result", "1.0.0")
            unit = ComputationWorker(configuration, port, Multiply(), NumberCodec(),
                                     input_type=input_type, rules_type=Rules, output_type=Result)
            registration = Registration(configuration, "control", "Rules", "1.0.0")

            def factory(registration=registration, unit=unit):
                factories.append(registration.computation.worker_id)
                return ComputationRunner(registration, unit)

            assert await supervisor.register(registration, port, factory) == registration
            rules = Data(Metadata(f"rules-{worker_id}", "rules", "Rules", "1.0.0", "application/json"),
                         content=json.dumps({"factor": factor}).encode())
            phases.append(Phase(worker_id, configuration,
                                Source("submission") if worker_id == "first" else Source("phase", "first"),
                                rules, Policy(), dependencies=() if worker_id == "first" else ("first",)))

        class Effects:
            async def execute(self, record, state):
                action = record.action
                if isinstance(action, (Dispatch, Transfer)):
                    # This test publishes to not-yet-started units; bind before
                    # ensure. Production already-awake publication needs a durable gate.
                    operation = communication.transfer if isinstance(action, Transfer) else communication.send
                    receipt = await operation(action.target_worker_id, action.request, action.data)
                    actual = action.request if isinstance(action, Dispatch) else replace(
                        action.request, message_id=receipt.message_id, parent_id=action.request.message_id,
                    )
                    context = Binding(record.request_id, action.action_id, actual, action.rules)
                    assert await supervisor.bind(context) == context
                    assert not isinstance(await supervisor.ensure(action.target_worker_id), SupervisorError)
                    return Evidence(record.request_id, action.action_id, record.claim_number, "dispatched", receipt)
                assert isinstance(action, Finish)
                projections.append(action.outputs)
                return Evidence(record.request_id, action.action_id, record.claim_number, "projected")

            async def reconcile(self, record, state):
                return Evidence(record.request_id, record.action.action_id, record.claim_number, "uncertain")

        coordinator = Coordinator(OrchestratorCore("control"), store, clock=lambda: NOW)
        dispatcher = Dispatcher(DispatcherConfig("executor"), store, coordinator, Effects(), clock=lambda: NOW)
        payload = Data(Metadata("input", "input", "NumberInput", "1.0.0", "application/json"), content=b'{"value":4}')
        workflow = Workflow("multiply", "1.0.0", "example.multiply", tuple(phases), ("second",))
        try:
            assert factories == []
            assert (await coordinator.handle(Start("start", "request", "correlation", workflow, payload))).status == "committed"
            for _ in range(2):
                dispatched = await dispatcher.step()
                assert dispatched.status == "completed", dispatched
                if isinstance(dispatched.record.action, Transfer):
                    assert dispatched.evidence.receipt.message_id != dispatched.record.action.request.message_id
                for _ in range(3):
                    delivery = await communication.recv("control")
                    lifecycle = None
                    if delivery.data.meta.kind == "event":
                        fields = json.loads(delivery.data.content)
                        fields["occurred_at"] = datetime.fromisoformat(fields["occurred_at"])
                        lifecycle = ComputationState(**fields)
                    observed = await coordinator.handle(Observe(delivery.request.message_id, "request", "correlation", Observation(delivery, lifecycle)))
                    assert observed.status == "committed", observed
            final = await dispatcher.step()
            assert final.status == "completed" and final.completion.outcome is None
            assert json.loads(projections[0][0].content) == {"value": 60}
            assert factories == ["first", "second"]
            assert (await store.load("request")).state is ExecutionState.COMPLETED
        finally:
            assert not isinstance(await supervisor.close(), SupervisorError)
        for own_stream in (control, first, second):
            assert own_stream.requests.empty() and not own_stream.data.items
    asyncio.run(asyncio.wait_for(run(), 10))
