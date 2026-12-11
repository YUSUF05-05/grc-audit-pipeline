"""Run explicitly: python -m pytest -q arch/tests/computation.py."""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone

import pytest

from arch.backend.worker.computation import ComputationWorker, InputError
from arch.backend.worker.generic import GenericWorker
from arch.backend.orchestrator.core import OrchestratorCore
from arch.interfaces.worker import WorkerInterface
from arch.models.message.data import Data
from arch.models.message.metadata import Metadata
from arch.models.message.request import Request
from arch.models.message.state import ComputationState
from arch.models.api.state import ExecutionState
from arch.models.orchestrator.cancel import Cancel
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.observation import Observation
from arch.models.orchestrator.observe import Observe
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.phase import Phase
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.source import Source
from arch.models.orchestrator.start import Start
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.tick import Tick
from arch.models.orchestrator.transfer import Transfer
from arch.models.orchestrator.workflow import Workflow
from arch.models.worker.computation import Computation
from arch.models.worker.generic import Worker
from arch.tests.worker import stream


@dataclass(frozen=True)
class NumberInput:
    value: int


@dataclass(frozen=True)
class Rules:
    factor: int


@dataclass(frozen=True)
class Result:
    value: int


class NumberCodec:
    def __init__(self, files=None):
        self.files = files or {}

    def decode(self, data, expected):
        content = data.content if data.content is not None else self.files[data.reference]
        return expected(**json.loads(content))

    def encode(self, value, metadata):
        return Data(meta=metadata, content=json.dumps(asdict(value)).encode())


class Multiply:
    def __init__(self):
        self.calls = []

    def process(self, input, rules):
        self.calls.append((input, rules))
        return Result(input.value * rules.factor)


def setup(processor=None, codec=None):
    control, computing, observing = stream("control"), stream("computing"), stream("observing")
    orchestrator = GenericWorker(Worker("orchestrator", control), {"compute": computing})
    communication = GenericWorker(Worker("compute", computing), {"orchestrator": control, "observer": observing})
    observer = GenericWorker(Worker("observer", observing), {})
    configuration = Computation(
        worker_id="compute", module_id="example.multiply", module_version="1.0.0",
        input_schema="NumberInput", input_version="1.0.0",
        output_schema="Result", output_version="1.0.0",
    )
    unit = ComputationWorker(
        configuration, communication, processor if processor is not None else Multiply(),
        codec if codec is not None else NumberCodec(),
        input_type=NumberInput, rules_type=Rules, output_type=Result,
    )
    return orchestrator, unit, observer


async def submit(orchestrator, message="REQUEST-1", number=4, *, schema="NumberInput", version="1.0.0", content=None, reference=None):
    payload = Data(
        meta=Metadata(id=f"DATA-{message}", kind="input", schema=schema, version=version, content_type="application/json"),
        content=(json.dumps({"value": number}).encode() if content is None else content) if reference is None else None,
        reference=reference,
    )
    req = Request(
        message_id=message, correlation_id=f"CORRELATION-{message}", operation="compute",
        sender_id="orchestrator", target_id="compute", data_id=payload.meta.id,
    )
    await orchestrator.send("compute", req, payload)
    return req


async def receive(worker, count):
    return [await worker.recv(worker.worker.id) for _ in range(count)]


def event(delivery):
    return json.loads(delivery.data.content)


def test_success_sends_running_result_then_completed_with_original_context():
    async def run():
        orchestrator, unit, _ = setup()
        req = await submit(orchestrator)
        rules = Rules(factor=3)
        returned = await unit.run("compute", "orchestrator", rules)
        started, result, finished = await receive(orchestrator, 3)
        assert event(started)["state"] == "running"
        assert result.data.meta.kind == "result"
        assert result.data.meta.schema == "Result"
        assert json.loads(result.data.content) == {"value": 12}
        assert returned.meta.id == result.data.meta.id
        assert event(finished)["state"] == "completed"
        assert event(finished)["result_id"] == result.data.meta.id
        assert event(finished)["result_message_id"] == result.request.message_id
        assert event(finished)["sequence"] == 2
        assert unit.processor.calls == [(NumberInput(4), rules)]
        for delivery in (started, result, finished):
            assert delivery.request.correlation_id == req.correlation_id
            assert delivery.request.parent_id == req.message_id
            assert delivery.request.sender_id == "compute"
            assert delivery.request.target_id == "orchestrator"
        assert len({d.request.message_id for d in (started, result, finished)}) == 3
        assert unit.communication.worker.stream.requests.empty()
        assert not unit.communication.worker.stream.data.items
    asyncio.run(run())


@pytest.mark.parametrize("failfirst", [False, True])
def test_core_actions_connect_real_workers_through_send_transfer_and_correlated_completion(failfirst):
    """A test-only effect runner verifies the contracts without adding a runtime."""
    class TransientMultiply(Multiply):
        def __init__(self):
            super().__init__()
            self.attempts = 0

        def process(self, input, rules):
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("Temporary computation failure")
            return super().process(input, rules)

    async def run():
        now = datetime.now(timezone.utc)
        control, first, second = stream("control"), stream("first"), stream("second")
        communication = GenericWorker(Worker("orchestrator", control), {"first": first, "second": second})
        units = []
        for worker_id, own_stream, input_type in (("first", first, NumberInput), ("second", second, Result)):
            port = GenericWorker(Worker(worker_id, own_stream), {"orchestrator": control})
            configuration = Computation(worker_id, "example.multiply", "1.0.0", input_type.__name__, "1.0.0", "Result", "1.0.0")
            processor = TransientMultiply() if failfirst and worker_id == "first" else Multiply()
            units.append(ComputationWorker(configuration, port, processor, NumberCodec(),
                                           input_type=input_type, rules_type=Rules, output_type=Result))
        rules = Data(Metadata("rules", "rules", "Rules", "1.0.0", "application/json"), content=b'{"factor":3}')
        secondrules = replace(rules, meta=replace(rules.meta, id="rules-second"), content=b'{"factor":5}')
        phases = (
            Phase("first", units[0].configuration, Source("submission"), rules, Policy(max_attempts=2 if failfirst else 1)),
            Phase("second", units[1].configuration, Source("phase", "first"), secondrules, Policy(), dependencies=("first",)),
        )
        workflow = Workflow("numbers", "1.0.0", "multiply", phases, ("second", "first"))
        payload = Data(Metadata("number", "input", "NumberInput", "1.0.0", "application/json"), content=b'{"value":4}')
        core = OrchestratorCore("orchestrator")
        initial = core.decide(None, Start("start", "request", "correlation", workflow, payload), now=now)
        assert initial.error is None
        state = initial.state
        action = initial.actions[0]
        receipt = await communication.send(action.target_worker_id, action.request, action.data)
        decision = core.decide(state, Outcome("sent-first", state.request_id, state.correlation_id,
                                             action.action_id, action.phase_id, "dispatched", receipt), now=now)
        assert decision.error is None
        state = decision.state
        async def observe_all(current, count=3):
            actions = []
            for delivery in await receive(communication, count):
                lifecycle = None
                if delivery.data.meta.kind == "event":
                    fields = event(delivery)
                    fields["occurred_at"] = datetime.fromisoformat(fields["occurred_at"])
                    lifecycle = ComputationState(**fields)
                command = Observe(delivery.request.message_id, current.request_id, current.correlation_id,
                                  Observation(delivery, lifecycle))
                decision = core.decide(current, command, now=now)
                assert decision.error is None
                current = decision.state
                actions.extend(decision.actions)
            return current, actions

        if failfirst:
            with pytest.raises(RuntimeError, match="Temporary computation failure"):
                await units[0].run("first", "orchestrator", Rules(3))
            state, actions = await observe_all(state, count=2)
            assert actions == []
            assert next(task for task in state.tasks if task.phase_id == "first").state is TaskState.RETRY_WAIT
            decision = core.decide(state, Tick("retry-tick", state.request_id, state.correlation_id), now=now)
            assert decision.error is None
            assert len(decision.actions) == 1
            state = decision.state
            action = decision.actions[0]
            assert action.request.message_id != initial.actions[0].request.message_id
            receipt = await communication.send(action.target_worker_id, action.request, action.data)
            decision = core.decide(state, Outcome("sent-first-retry", state.request_id, state.correlation_id,
                                                 action.action_id, action.phase_id, "dispatched", receipt), now=now)
            assert decision.error is None
            state = decision.state
        await units[0].run("first", "orchestrator", Rules(3))
        state, actions = await observe_all(state)
        assert len(actions) == 1 and isinstance(actions[0], Transfer)
        action = actions[0]
        receipt = await communication.transfer(action.target_worker_id, action.request, action.data)
        assert receipt.message_id != action.request.message_id
        decision = core.decide(state, Outcome("sent-second", state.request_id, state.correlation_id,
                                             action.action_id, action.phase_id, "dispatched", receipt), now=now)
        assert decision.error is None
        state = decision.state
        await units[1].run("second", "orchestrator", Rules(5))
        state, actions = await observe_all(state)
        assert state.state is ExecutionState.COMPLETED
        assert len(actions) == 1 and isinstance(actions[0], Finish)
        assert [json.loads(output.content)["value"] for output in actions[0].outputs] == [60, 12]
        for assigned in (control, first, second):
            assert assigned.requests.empty()
            assert not assigned.data.items

    asyncio.run(asyncio.wait_for(run(), timeout=10))


@pytest.mark.parametrize("cause", ["cancellation", "timeout"])
def test_stopping_finishes_only_after_running_computation_has_actually_stopped(cause):
    """The test runner confirms quiescence; issuing Stop alone is insufficient."""
    async def run():
        entered, exited, blocker = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class Waiting:
            async def process(self, input, rules):
                entered.set()
                try:
                    await blocker.wait()
                finally:
                    exited.set()
                return Result(input.value * rules.factor)

        communication, unit, _ = setup(processor=Waiting())
        core = OrchestratorCore("orchestrator")
        now = datetime.now(timezone.utc)
        rules = Data(Metadata("rules", "rules", "Rules", "1.0.0", "application/json"), content=b'{"factor":3}')
        phase = Phase("compute", unit.configuration, Source("submission"), rules,
                      Policy(timeout_seconds=10 if cause == "timeout" else None))
        workflow = Workflow("waiting", "1.0.0", "example.wait", (phase,), ("compute",))
        payload = Data(Metadata("input", "input", "NumberInput", "1.0.0", "application/json"), content=b'{"value":4}')
        initial = core.decide(None, Start("start", "request", "correlation", workflow, payload), now=now)
        action = initial.actions[0]
        receipt = await communication.send(action.target_worker_id, action.request, action.data)
        decision = core.decide(initial.state, Outcome("sent", "request", "correlation", action.action_id,
                                                     action.phase_id, "dispatched", receipt), now=now)
        assert decision.error is None
        state = decision.state
        job = asyncio.create_task(unit.run("compute", "orchestrator", Rules(3)))
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            delivery = await communication.recv("orchestrator")
            fields = event(delivery)
            fields["occurred_at"] = datetime.fromisoformat(fields["occurred_at"])
            running = core.decide(state, Observe("running", "request", "correlation",
                                                Observation(delivery, ComputationState(**fields))), now=now)
            assert running.error is None
            if cause == "timeout":
                clock = running.state.tasks[0].deadline
                pending = core.decide(running.state, Tick("timeout-tick", "request", "correlation"), now=clock)
            else:
                clock = now
                pending = core.decide(running.state, Cancel("cancel", "request", "correlation"), now=clock)
            assert pending.error is None
            assert pending.state.state is ExecutionState.RUNNING
            assert pending.state.tasks[0].state is (TaskState.TIMING_OUT if cause == "timeout" else TaskState.CANCELLING)
            assert len(pending.actions) == 1 and isinstance(pending.actions[0], Stop)
            stop = pending.actions[0]
            assert stop.request_message_id == receipt.message_id
            assert not job.done() and not exited.is_set()

            job.cancel()
            with pytest.raises(asyncio.CancelledError):
                await job
            assert exited.is_set() and job.done()
            confirmed = core.decide(pending.state, Outcome("stopped", "request", "correlation", stop.action_id,
                                                          stop.phase_id, "cancelled"), now=clock)
            assert confirmed.error is None
            assert confirmed.state.state is (ExecutionState.FAILED if cause == "timeout" else ExecutionState.CANCELLED)
            assert len(confirmed.actions) == 1 and isinstance(confirmed.actions[0], Finish)
            assert confirmed.actions[0].outputs == ()
            if cause == "timeout":
                assert confirmed.actions[0].error.code == "computation.timeout"
            assert communication.worker.stream.requests.empty()
            assert not communication.worker.stream.data.items
            assert unit.communication.worker.stream.requests.empty()
            assert not unit.communication.worker.stream.data.items
        finally:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    asyncio.run(asyncio.wait_for(run(), timeout=10))


def test_public_input_process_output_reuse_the_communication_worker():
    async def run():
        orchestrator, unit, _ = setup()
        await submit(orchestrator)
        delivery, value = await unit.input("compute")
        assert value == NumberInput(4)
        result = await unit.process(value, Rules(2))
        payload = unit.codec.encode(result, Metadata("OUTPUT-1", "result", "Result", "1.0.0", "application/json"))
        req = Request("OUT-1", delivery.request.correlation_id, "result", "compute", "orchestrator", "OUTPUT-1", delivery.request.message_id)
        receipt = await unit.output("orchestrator", req, payload)
        assert receipt.status == "queued"
        assert json.loads((await orchestrator.recv("orchestrator")).data.content) == {"value": 8}
    asyncio.run(run())


def test_explicit_destination_is_used_and_transfer_is_never_called():
    async def forbidden(*args):
        raise AssertionError("Computation worker must never call transfer")

    async def run():
        orchestrator, unit, observer = setup()
        unit.communication.transfer = forbidden
        await submit(orchestrator)
        await unit.run("compute", "observer", Rules(2))
        deliveries = await receive(observer, 3)
        assert all(d.request.target_id == "observer" for d in deliveries)
        assert event(deliveries[-1])["state"] == "completed"
        assert orchestrator.worker.stream.requests.empty()
    asyncio.run(run())


@pytest.mark.parametrize("changes", [{"schema": "OtherInput"}, {"version": "2.0.0"}, {"content": b"not-json"}])
def test_invalid_input_reports_failure_without_processing(changes):
    async def run():
        orchestrator, unit, _ = setup()
        await submit(orchestrator, **changes)
        with pytest.raises(InputError):
            await unit.run("compute", "orchestrator", Rules(2))
        failed = await orchestrator.recv("orchestrator")
        assert event(failed)["state"] == "failed"
        assert event(failed)["phase"] == "input"
        assert event(failed)["sequence"] == 1
        assert not unit.processor.calls
        assert orchestrator.worker.stream.requests.empty()
    asyncio.run(run())


def test_decoder_cannot_return_an_object_of_the_wrong_type():
    class WrongDecoder(NumberCodec):
        def decode(self, data, expected):
            return {"value": 4}

    async def run():
        orchestrator, unit, _ = setup(codec=WrongDecoder())
        await submit(orchestrator)
        with pytest.raises(InputError):
            await unit.run("compute", "orchestrator", Rules(2))
        assert event(await orchestrator.recv("orchestrator"))["error_type"] == "TypeError"
        assert not unit.processor.calls
    asyncio.run(run())


def test_referenced_input_is_loaded_by_the_injected_codec():
    async def run():
        orchestrator, unit, _ = setup(codec=NumberCodec({"inputs/one": b'{"value":7}'}))
        await submit(orchestrator, reference="inputs/one")
        await unit.run("compute", "orchestrator", Rules(2))
        _, result, _ = await receive(orchestrator, 3)
        assert json.loads(result.data.content) == {"value": 14}
    asyncio.run(run())


def test_rules_are_checked_before_the_handler_is_called():
    async def run():
        orchestrator, unit, _ = setup()
        await submit(orchestrator)
        with pytest.raises(TypeError, match="Rules"):
            await unit.run("compute", "orchestrator", {"factor": 2})
        started, failed = await receive(orchestrator, 2)
        assert event(started)["state"] == "running"
        assert event(failed)["phase"] == "process"
        assert event(failed)["state"] == "failed"
        assert not unit.processor.calls
    asyncio.run(run())


@pytest.mark.parametrize("wrong_type", [False, True])
def test_processor_failure_or_invalid_output_never_announces_completion(wrong_type):
    class FailingProcessor:
        def process(self, input, rules):
            if wrong_type:
                return "wrong-result-type"
            raise ValueError("calculation failed")

    async def run():
        orchestrator, unit, _ = setup(processor=FailingProcessor())
        await submit(orchestrator)
        with pytest.raises((ValueError, TypeError)):
            await unit.run("compute", "orchestrator", Rules(2))
        started, failed = await receive(orchestrator, 2)
        assert event(started)["state"] == "running"
        assert event(failed)["state"] == "failed"
        assert event(failed)["phase"] == "process"
        assert orchestrator.worker.stream.requests.empty()
    asyncio.run(run())


@pytest.mark.parametrize("bad_metadata", [False, True])
def test_encoding_failure_or_changed_output_contract_reports_output_failure(bad_metadata):
    class BadEncoder(NumberCodec):
        def encode(self, value, metadata):
            if bad_metadata:
                return super().encode(value, replace(metadata, schema="Unrelated"))
            raise ValueError("cannot encode result")

    async def run():
        orchestrator, unit, _ = setup(codec=BadEncoder())
        await submit(orchestrator)
        with pytest.raises(ValueError):
            await unit.run("compute", "orchestrator", Rules(2))
        _, failed = await receive(orchestrator, 2)
        assert event(failed)["phase"] == "output"
        assert event(failed)["state"] == "failed"
        assert orchestrator.worker.stream.requests.empty()
    asyncio.run(run())


def test_concurrent_runs_keep_request_rules_and_state_context_separate():
    class AsyncProcessor:
        async def process(self, input, rules):
            await asyncio.sleep(0)
            return Result(input.value * rules.factor)

    async def run():
        orchestrator, unit, _ = setup(processor=AsyncProcessor())
        await submit(orchestrator, "FIRST", 4)
        await submit(orchestrator, "SECOND", 7)
        await asyncio.gather(unit.run("compute", "orchestrator", Rules(2)), unit.run("compute", "orchestrator", Rules(3)))
        deliveries = await receive(orchestrator, 6)
        grouped = {name: [d for d in deliveries if d.request.parent_id == name] for name in ("FIRST", "SECOND")}
        for name, expected in (("FIRST", 8), ("SECOND", 21)):
            started, result, completed = grouped[name]
            assert event(started)["request_id"] == name
            assert json.loads(result.data.content)["value"] == expected
            assert event(completed)["result_id"] == result.data.meta.id
            assert all(d.request.correlation_id == f"CORRELATION-{name}" for d in grouped[name])
    asyncio.run(run())


@pytest.mark.parametrize("fail_at", [2, 3])
def test_result_and_completion_publication_failures_are_distinguished(fail_at):
    class FailingQueue:
        def __init__(self):
            self.items = asyncio.Queue()
            self.count = 0

        async def put(self, req):
            self.count += 1
            if self.count == fail_at:
                raise OSError("publication unavailable")
            await self.items.put(req)

        async def get(self):
            return await self.items.get()

    async def run():
        orchestrator, unit, _ = setup()
        outgoing = replace(orchestrator.worker.stream, requests=FailingQueue())
        orchestrator = GenericWorker(Worker("orchestrator", outgoing), {"compute": unit.communication.worker.stream})
        communication = GenericWorker(unit.communication.worker, {"orchestrator": outgoing})
        unit = ComputationWorker(unit.configuration, communication, unit.processor, unit.codec, input_type=NumberInput, rules_type=Rules, output_type=Result)
        await submit(orchestrator)
        with pytest.raises(OSError, match="publication unavailable"):
            await unit.run("compute", "orchestrator", Rules(2))
        deliveries = await receive(orchestrator, 2)
        assert event(deliveries[0])["state"] == "running"
        if fail_at == 2:
            assert event(deliveries[1])["state"] == "failed"
            assert event(deliveries[1])["phase"] == "output"
        else:
            # The result exists; a missing completion notification is not a failed calculation.
            assert deliveries[1].data.meta.kind == "result"
        assert outgoing.requests.items.empty()
    asyncio.run(run())


def test_constructor_rejects_mismatched_worker_identity():
    _, unit, _ = setup()
    with pytest.raises(ValueError, match="identities must match"):
        ComputationWorker(
            replace(unit.configuration, worker_id="another"), unit.communication, unit.processor, unit.codec,
            input_type=NumberInput, rules_type=Rules, output_type=Result,
        )


def test_computation_accepts_an_alternative_communication_implementation():
    class AlternativeCommunication:
        """A separate port implementation; it does not inherit GenericWorker."""

        def __init__(self, delegate):
            self.worker = delegate.worker
            self.delegate = delegate
            self.calls = []

        async def recv(self, workerId):
            self.calls.append("recv")
            return await self.delegate.recv(workerId)

        async def send(self, workerId, req, data):
            self.calls.append("send")
            return await self.delegate.send(workerId, req, data)

        async def transfer(self, workerId, req, data):
            raise AssertionError("Computation must not transfer")

    async def run():
        orchestrator, original, _ = setup()
        communication = AlternativeCommunication(original.communication)
        assert isinstance(communication, WorkerInterface)
        assert not isinstance(communication, GenericWorker)
        unit = ComputationWorker(
            original.configuration, communication, original.processor, original.codec,
            input_type=NumberInput, rules_type=Rules, output_type=Result,
        )
        await submit(orchestrator)
        await unit.run("compute", "orchestrator", Rules(3))
        started, result, completed = await receive(orchestrator, 3)
        assert event(started)["state"] == "running"
        assert json.loads(result.data.content) == {"value": 12}
        assert event(completed)["state"] == "completed"
        assert communication.calls == ["recv", "send", "send", "send"]
    asyncio.run(run())
