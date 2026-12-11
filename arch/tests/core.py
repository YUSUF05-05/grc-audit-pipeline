"""Core contracts and pure workflow decisions; no runtime is invoked."""

from __future__ import annotations

import ast
import importlib
import inspect
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

from arch.interfaces.core import Command, CoreInterface
from arch.backend.orchestrator.core import OrchestratorCore
from arch.models.api.state import ExecutionState
from arch.models.message.data import Data
from arch.models.message.delivery import Delivery
from arch.models.message.metadata import Metadata
from arch.models.message.receipt import Receipt
from arch.models.message.request import Request
from arch.models.message.state import ComputationState
from arch.models.orchestrator.cancel import Cancel
from arch.models.orchestrator.decision import Decision
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.observation import Observation
from arch.models.orchestrator.observe import Observe
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.phase import Phase
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.retry import Retry
from arch.models.orchestrator.source import Source
from arch.models.orchestrator.start import Start
from arch.models.orchestrator.state import State
from arch.models.orchestrator.task import Task
from arch.models.orchestrator.tick import Tick
from arch.models.orchestrator.transfer import Transfer
from arch.models.orchestrator.workflow import Workflow
from arch.models.worker.computation import Computation


def data(identifier, schema):
    return Data(Metadata(identifier, "input", schema, "1.0.0", "application/json"), reference=f"objects/{identifier}")


def test_workflow_can_describe_dependencies_without_worker_instances_or_domain_objects():
    rules = data("RULES-1", "ExampleRules")
    first = Phase(
        "prepare", Computation("worker-A", "example.prepare", "1.0.0", "Input", "1.0.0", "Prepared", "1.0.0"),
        Source("submission"), rules, Policy(),
    )
    second = Phase(
        "consume", Computation("worker-B", "example.consume", "1.0.0", "Prepared", "1.0.0", "Output", "1.0.0"),
        Source("phase", "prepare"), rules, Policy(max_attempts=2), dependencies=("prepare",),
    )
    definition = Workflow("WORKFLOW-1", "1.0.0", "example.operation", (first, second), ("consume",))
    start = Start("COMMAND-1", "REQUEST-1", "CORRELATION-1", definition, data("INPUT-1", "Input"))
    assert start.workflow.phases[1].source.phase_id == "prepare"
    assert start.workflow.phases[1].rules is rules
    with pytest.raises(FrozenInstanceError):
        first.dependencies = ("consume",)


def test_transfer_outcome_can_record_actual_message_identity_independently_of_source():
    now = datetime.now(timezone.utc)
    source = Request("SOURCE-MESSAGE", "CORRELATION-1", "compute", "orchestrator", "worker-B", "INPUT-1")
    action = Transfer("ACTION-1", "consume", "worker-B", source, data("INPUT-1", "Prepared"), data("RULES-1", "ExampleRules"))
    actual = Receipt("NEW-DELIVERY", "CORRELATION-1", "stream-B", "orchestrator", "worker-B", "INPUT-1", "queued", now)
    outcome = Outcome("COMMAND-2", "REQUEST-1", "CORRELATION-1", action.action_id, action.phase_id, "dispatched", receipt=actual)
    task = Task("TASK-1", "consume", TaskState.QUEUED, 1, action.action_id, outcome.receipt)
    assert task.dispatch_receipt.message_id != action.request.message_id
    assert task.dispatch_receipt.message_id == "NEW-DELIVERY"


def test_core_port_is_synchronous_and_accepts_all_defined_command_types():
    annotations = get_type_hints(CoreInterface.decide)
    assert not inspect.iscoroutinefunction(CoreInterface.decide)
    assert annotations["return"] is Decision
    assert set(get_args(Command)) == {Start, Observe, Cancel, Retry, Tick, Outcome}
    for model in (Decision, Workflow, Phase, State, Task):
        get_type_hints(model)


def test_core_contract_imports_have_no_backend_runtime_or_io_dependencies():
    root = Path(__file__).resolve().parents[1]
    paths = [root / "interfaces/core.py", *(root / "models/orchestrator").glob("*.py")]
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(("arch.backend", "backend.", "asyncio", "sqlite3")), path
    # Import every model to expose dependency cycles even in rarely used commands.
    for path in (root / "models/orchestrator").glob("*.py"):
        if path.name != "__init__.py":
            importlib.import_module(f"arch.models.orchestrator.{path.stem}")


NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


def starting():
    rules = data("RULES-1", "ExampleRules")
    prepare = Phase(
        "prepare", Computation("worker-A", "example.prepare", "1.0.0", "Input", "1.0.0", "Prepared", "1.0.0"),
        Source("submission"), rules, Policy(),
    )
    consume = Phase(
        "consume", Computation("worker-B", "example.consume", "1.0.0", "Prepared", "1.0.0", "Output", "1.0.0"),
        Source("phase", "prepare"), rules, Policy(max_attempts=2), dependencies=("prepare",),
    )
    workflow = Workflow("FLOW-1", "1.0.0", "example.operation", (prepare, consume), ("consume",))
    return Start("START-1", "REQUEST-1", "CORRELATION-1", workflow, data("INPUT-1", "Input"))


def change_phase(definition, position, **changes):
    phases = list(definition.phases)
    phases[position] = replace(phases[position], **changes)
    return replace(definition, phases=tuple(phases))


def test_start_initializes_tasks_and_dispatches_only_the_ready_root():
    core = OrchestratorCore("control-worker")
    command = starting()
    decision = core.decide(None, command, now=NOW)
    assert isinstance(core, CoreInterface)
    assert decision.error is None
    assert decision.expected_revision is None
    assert decision.state.revision == 1
    assert decision.state.state is ExecutionState.QUEUED
    assert decision.state.workflow is command.workflow
    assert decision.state.input is command.data
    assert decision.state.seen_commands == (command.command_id,)
    tasks = {task.phase_id: task for task in decision.state.tasks}
    assert tasks["prepare"].state is TaskState.DISPATCHING
    assert tasks["prepare"].attempt_number == 1
    assert tasks["prepare"].dispatch_receipt is None
    assert tasks["consume"].state is TaskState.BLOCKED
    assert tasks["consume"].attempt_number == 0
    assert len(decision.actions) == 1
    action = decision.actions[0]
    assert action.phase_id == "prepare"
    assert action.target_worker_id == "worker-A"
    assert action.request.sender_id == "control-worker"
    assert action.request.target_id == "worker-A"
    assert action.request.correlation_id == command.correlation_id
    assert action.request.data_id == command.data.meta.id
    assert action.request.operation == "example.prepare"
    assert action.data is command.data
    assert action.rules is command.workflow.phases[0].rules
    assert action.action_id == tasks["prepare"].dispatch_action_id


def test_independent_roots_are_all_scheduled_and_task_ids_are_unique():
    command = starting()
    other = replace(command.workflow.phases[0], id="another", unit=replace(command.workflow.phases[0].unit, worker_id="worker-C"))
    # A phase may wait on another while still consuming the original submission.
    delayed = replace(other, id="delayed", dependencies=("prepare",))
    command = replace(command, workflow=replace(command.workflow, phases=(*command.workflow.phases, other, delayed)))
    decision = OrchestratorCore("control").decide(None, command, now=NOW)
    assert decision.error is None
    assert [action.phase_id for action in decision.actions] == ["another", "prepare"]
    assert len({task.id for task in decision.state.tasks}) == 4
    assert len({action.request.message_id for action in decision.actions}) == 2
    assert next(task for task in decision.state.tasks if task.phase_id == "delayed").state is TaskState.BLOCKED


def test_start_replay_is_deterministic_and_existing_execution_is_not_redispatched():
    core = OrchestratorCore("control")
    command = starting()
    first = core.decide(None, command, now=NOW)
    assert core.decide(None, command, now=NOW) == first
    replay = core.decide(first.state, command, now=NOW)
    assert replay.error is None
    assert replay.state is first.state
    assert replay.expected_revision == first.state.revision
    assert replay.actions == ()
    repeated = core.decide(first.state, replace(command, command_id="START-AGAIN"), now=NOW)
    assert repeated.state is first.state
    assert repeated.actions == ()
    assert repeated.error is None


@pytest.mark.parametrize("changed", ["payload", "workflow", "request", "correlation"])
def test_conflicting_starts_preserve_existing_state_and_emit_no_effects(changed):
    core = OrchestratorCore("control")
    command = starting()
    state = core.decide(None, command, now=NOW).state
    if changed == "payload":
        command = replace(command, data=data("OTHER-INPUT", "Input"))
    elif changed == "workflow":
        command = replace(command, workflow=replace(command.workflow, version="2.0.0"))
    elif changed == "request":
        command = replace(command, request_id="OTHER-REQUEST")
    else:
        command = replace(command, correlation_id="OTHER-CORRELATION")
    rejected = core.decide(state, command, now=NOW)
    assert rejected.error.code in ("start.conflict", "request.conflict")
    assert rejected.state is state
    assert rejected.expected_revision == state.revision
    assert rejected.actions == ()


@pytest.mark.parametrize("change", [
    lambda w: replace(w, phases=()),
    lambda w: replace(w, phases=list(w.phases)),
    lambda w: replace(w, phases=(w.phases[0], w.phases[0])),
    lambda w: change_phase(w, 1, dependencies=("missing",)),
    lambda w: change_phase(w, 0, dependencies=("prepare",)),
    lambda w: change_phase(w, 1, dependencies=("prepare", "prepare")),
    lambda w: change_phase(w, 0, dependencies=("consume",)),
    lambda w: change_phase(w, 1, source=Source("phase", "missing")),
    lambda w: change_phase(w, 1, dependencies=()),
    lambda w: change_phase(w, 0, source=Source("submission", "prepare")),
    lambda w: change_phase(w, 0, source=Source("unknown")),
    lambda w: replace(w, outputs=("missing",)),
    lambda w: replace(w, outputs=("consume", "consume")),
    lambda w: change_phase(w, 0, unit=replace(w.phases[0].unit, input_schema="Other")),
    lambda w: change_phase(w, 1, unit=replace(w.phases[1].unit, input_version="2.0.0")),
    lambda w: change_phase(w, 1, unit=replace(w.phases[1].unit, worker_id="worker-A")),
    lambda w: change_phase(w, 0, rules=replace(w.phases[0].rules, reference=None)),
    lambda w: change_phase(w, 0, rules=data("INPUT-1", "ConflictingRules")),
])
def test_invalid_workflows_never_create_execution_state_or_actions(change):
    command = starting()
    command = replace(command, workflow=change(command.workflow))
    decision = OrchestratorCore("control").decide(None, command, now=NOW)
    assert decision.error.code == "workflow.invalid"
    assert decision.state is None
    assert decision.actions == ()


@pytest.mark.parametrize("policy", [
    Policy(max_attempts=0), Policy(max_attempts=True),
    Policy(retry_delay_seconds=-1), Policy(retry_delay_seconds=float("nan")),
    Policy(retry_delay_seconds=10**1000), Policy(timeout_seconds=0),
    Policy(timeout_seconds=-1), Policy(timeout_seconds=True), Policy(timeout_seconds=float("inf")),
])
def test_invalid_policy_numbers_are_reported_without_executing_anything(policy):
    command = starting()
    command = replace(command, workflow=change_phase(command.workflow, 0, policy=policy))
    decision = OrchestratorCore("control").decide(None, command, now=NOW)
    assert decision.error.code == "workflow.invalid"
    assert decision.actions == ()


@pytest.mark.parametrize("now", [datetime(2026, 12, 11), None, "2026-12-11"])
def test_core_requires_an_explicit_aware_clock(now):
    decision = OrchestratorCore("control").decide(None, starting(), now=now)
    assert decision.error.code == "command.invalid"
    assert decision.actions == ()


def test_invalid_identifier_encoding_is_a_structured_rejection():
    command = replace(starting(), request_id="invalid-\ud800")
    decision = OrchestratorCore("control").decide(None, command, now=NOW)
    assert decision.error.code == "command.invalid"
    assert decision.actions == ()


def test_cancel_requires_existing_state_and_waits_for_dispatch_publication_feedback():
    core = OrchestratorCore("control")
    start = starting()
    command = Cancel("CANCEL-1", start.request_id, start.correlation_id)
    missing = core.decide(None, command, now=NOW)
    assert missing.error.code == "state.missing"
    state = core.decide(None, start, now=NOW).state
    pending = core.decide(state, command, now=NOW)
    assert pending.error is None
    assert pending.state.cancellation_requested
    assert pending.state.state is ExecutionState.QUEUED
    assert next(task for task in pending.state.tasks if task.phase_id == "prepare").state is TaskState.DISPATCHING
    assert next(task for task in pending.state.tasks if task.phase_id == "consume").state is TaskState.CANCELLED
    assert pending.actions == ()


def test_data_remains_opaque_and_only_supplied_envelope_metadata_is_validated():
    command = starting()
    opaque = replace(command.data, reference=None, content=b"not a domain JSON object")
    accepted = OrchestratorCore("control").decide(None, replace(command, data=opaque), now=NOW)
    assert accepted.error is None
    assert accepted.actions[0].data.content == opaque.content
    bad_size = replace(opaque, meta=replace(opaque.meta, size=999))
    rejected = OrchestratorCore("control").decide(None, replace(command, data=bad_size), now=NOW)
    assert rejected.error.code == "workflow.invalid"


def test_deep_workflows_are_validated_without_recursive_traversal():
    rules = data("RULES", "ExampleRules")
    phases = []
    for index in range(1100):
        phase_id = f"phase-{index:04d}"
        previous = f"phase-{index-1:04d}"
        phases.append(Phase(
            phase_id,
            Computation(f"worker-{index}", "example.unit", "1.0.0", "Input", "1.0.0", "Input", "1.0.0"),
            Source("submission") if index == 0 else Source("phase", previous),
            rules, Policy(), dependencies=() if index == 0 else (previous,),
        ))
    definition = Workflow("deep", "1.0.0", "example.deep", tuple(phases), (phases[-1].id,))
    command = Start("START", "REQUEST", "CORRELATION", definition, data("INPUT", "Input"))
    decision = OrchestratorCore("control").decide(None, command, now=NOW)
    assert decision.error is None
    assert len(decision.state.tasks) == 1100
    assert len(decision.actions) == 1


def test_core_implementation_imports_no_communication_storage_or_domain_runtime():
    root = Path(__file__).resolve().parents[1] / "backend/orchestrator"
    forbidden = ("arch.backend.worker", "backend.", "asyncio", "sqlite3", "pathlib", "socket")
    # Runtime services share the package; only the pure core and its validators
    # must remain independent of communication, storage and scheduling runtimes.
    for path in (root / "core.py", root / "validation.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(forbidden), path
            elif isinstance(node, ast.Import):
                assert not any(alias.name.startswith(forbidden) for alias in node.names), path


def taskof(state, phase="prepare"):
    return next(task for task in state.tasks if task.phase_id == phase)


def dispatching(command=None):
    core = OrchestratorCore("control")
    decision = core.decide(None, command or starting(), now=NOW)
    assert decision.error is None
    return core, decision


def dispatched(state, action, *, message_id=None, command_id=None):
    receipt = Receipt(
        message_id or action.request.message_id, state.correlation_id, f"stream-{action.target_worker_id}",
        "control", action.target_worker_id, action.data.meta.id, "queued", NOW,
    )
    return Outcome(command_id or f"sent-{action.phase_id}", state.request_id, state.correlation_id,
                   action.action_id, action.phase_id, "dispatched", receipt)


def queued():
    core, initial = dispatching()
    outcome = dispatched(initial.state, initial.actions[0])
    decision = core.decide(initial.state, outcome, now=NOW)
    assert decision.error is None
    return core, decision.state


def resultof(state, phase="prepare", *, parent=None):
    task = taskof(state, phase)
    unit = next(item.unit for item in state.workflow.phases if item.id == phase)
    payload = Data(Metadata(f"output-{phase}", "result", unit.output_schema, unit.output_version,
                            unit.output_content_type), reference=f"objects/output-{phase}")
    request = Request(f"result-{phase}", state.correlation_id, "computation.result", unit.worker_id,
                      "control", payload.meta.id, parent or task.dispatch_receipt.message_id)
    receipt = Receipt(request.message_id, request.correlation_id, "stream-control", request.sender_id,
                      request.target_id, request.data_id, "received", NOW)
    return Observe(f"observe-{request.message_id}", state.request_id, state.correlation_id,
                   Observation(Delivery(request, payload, receipt)))


def eventof(state, phase="prepare", *, status="completed", sequence=2, parent=None):
    result = resultof(state, phase, parent=parent).observation.delivery
    unit = next(item.unit for item in state.workflow.phases if item.id == phase)
    lifecycle = ComputationState(
        result.request.parent_id, state.correlation_id, unit.worker_id, unit.module_id, unit.module_version,
        status, "output" if status == "completed" else "process", sequence, NOW,
        result.data.meta.id if status == "completed" else None,
        result.request.message_id if status == "completed" else None,
        "ExampleError" if status == "failed" else None, "failure" if status == "failed" else None,
    )
    payload = Data(Metadata(f"event-{phase}-{status}-{sequence}", "event", "ComputationState", "1.0.0",
                            "application/json"), content=b"decoded by runtime, opaque to core")
    request = replace(result.request, message_id=payload.meta.id, operation="computation.state", data_id=payload.meta.id)
    receipt = replace(result.receipt, message_id=request.message_id, data_id=request.data_id)
    return Observe(f"observe-{request.message_id}", state.request_id, state.correlation_id,
                   Observation(Delivery(request, payload, receipt), lifecycle))


def test_dispatch_receipt_is_recorded_once_and_duplicate_command_has_no_effects():
    core, initial = dispatching()
    command = dispatched(initial.state, initial.actions[0])
    decision = core.decide(initial.state, command, now=NOW)
    assert decision == core.decide(initial.state, command, now=NOW)
    assert decision.expected_revision == initial.state.revision
    assert decision.state.revision == initial.state.revision + 1
    assert taskof(decision.state).state is TaskState.QUEUED
    assert taskof(decision.state).dispatch_receipt is command.receipt
    assert decision.actions == ()
    for replay in (command, replace(command, command_id="new-receipt-command")):
        duplicate = core.decide(decision.state, replay, now=NOW)
        assert duplicate.state is decision.state
        assert duplicate.error is None
        assert duplicate.actions == ()


@pytest.mark.parametrize("field,value", [
    ("message_id", "wrong-message"), ("correlation_id", "wrong-correlation"),
    ("sender_id", "other-control"), ("target_id", "worker-B"), ("data_id", "wrong-input"),
    ("stream_id", ""), ("occurred_at", datetime(2026, 12, 11)), ("status", "completed"),
])
def test_wrong_dispatch_receipts_cannot_record_an_attempt(field, value):
    core, initial = dispatching()
    command = dispatched(initial.state, initial.actions[0])
    command = replace(command, receipt=replace(command.receipt, **{field: value}))
    rejected = core.decide(initial.state, command, now=NOW)
    assert rejected.error.code == "outcome.invalid"
    assert rejected.state is initial.state
    assert rejected.actions == ()


def test_outcome_rejects_unknown_phase_and_ignores_a_stale_action():
    core, initial = dispatching()
    command = dispatched(initial.state, initial.actions[0])
    rejected = core.decide(initial.state, replace(command, phase_id="unknown"), now=NOW)
    assert rejected.error.code == "outcome.invalid"
    stale = core.decide(initial.state, replace(command, action_id="previous-action"), now=NOW)
    assert stale.error is None
    assert stale.state is initial.state
    assert stale.actions == ()


@pytest.mark.parametrize("completion_first", [False, True])
def test_dependencies_require_both_matching_result_and_completion_in_either_order(completion_first):
    core, state = queued()
    commands = [resultof(state), eventof(state)]
    if completion_first:
        commands.reverse()
    first = core.decide(state, commands[0], now=NOW)
    assert first.error is None
    assert first.actions == ()
    assert taskof(first.state).state is TaskState.RUNNING
    assert taskof(first.state, "consume").state is TaskState.BLOCKED
    assert first.state.state is ExecutionState.RUNNING
    assert first.state.seen_messages == (commands[0].observation.delivery.request.message_id,)
    completed = core.decide(first.state, commands[1], now=NOW)
    assert completed == core.decide(first.state, commands[1], now=NOW)
    assert completed.error is None
    assert taskof(completed.state).state is TaskState.COMPLETED
    assert taskof(completed.state, "consume").state is TaskState.DISPATCHING
    assert len(completed.actions) == 1
    transfer = completed.actions[0]
    assert isinstance(transfer, Transfer)
    assert transfer.phase_id == "consume"
    assert transfer.target_worker_id == "worker-B"
    assert transfer.data is taskof(completed.state).result
    assert transfer.request.message_id == "result-prepare"
    assert transfer.request.operation == "example.consume"
    assert transfer.request.parent_id == taskof(state).dispatch_receipt.message_id
    assert transfer.rules is state.workflow.phases[1].rules
    replay = core.decide(completed.state, replace(commands[1], command_id="replayed-command"), now=NOW)
    assert replay.state is completed.state
    assert replay.actions == ()


def test_transfer_receipt_becomes_the_next_attempt_identity_and_final_output_is_projected_once():
    core, state = queued()
    state = core.decide(state, resultof(state), now=NOW).state
    decision = core.decide(state, eventof(state), now=NOW)
    transfer = decision.actions[0]
    command = dispatched(decision.state, transfer, message_id="actual-transfer-message")
    state = core.decide(decision.state, command, now=NOW).state
    assert taskof(state, "consume").dispatch_receipt.message_id == "actual-transfer-message"
    assert taskof(state, "consume").dispatch_receipt.message_id != transfer.request.message_id
    stale = core.decide(state, resultof(state, "consume", parent=transfer.request.message_id), now=NOW)
    assert stale.state is state
    assert stale.error is None
    state = core.decide(state, eventof(state, "consume"), now=NOW).state
    assert state.state is ExecutionState.RUNNING
    result = resultof(state, "consume")
    finished = core.decide(state, result, now=NOW)
    assert finished.error is None
    assert finished.state.state is ExecutionState.COMPLETED
    assert all(task.state is TaskState.COMPLETED for task in finished.state.tasks)
    assert len(finished.actions) == 1
    finish = finished.actions[0]
    assert isinstance(finish, Finish)
    assert finish.state is ExecutionState.COMPLETED
    assert finish.outputs == (result.observation.delivery.data,)
    assert finish.error is None
    replay = core.decide(finished.state, replace(result, command_id="duplicate-result"), now=NOW)
    assert replay.state is finished.state
    assert replay.actions == ()


def test_observations_before_dispatch_receipt_are_explicitly_deferred_without_deduplication():
    core, initial = dispatching()
    outcome = dispatched(initial.state, initial.actions[0])
    ready = core.decide(initial.state, outcome, now=NOW).state
    observation = resultof(ready)
    deferred = core.decide(initial.state, observation, now=NOW)
    assert deferred.error.code == "dispatch.pending"
    assert deferred.state is initial.state
    assert deferred.actions == ()
    accepted = core.decide(ready, observation, now=NOW)
    assert accepted.error is None
    assert taskof(accepted.state).result is observation.observation.delivery.data


def test_running_events_and_late_sequences_do_not_downgrade_completion_waiting_for_result():
    core, state = queued()
    running = eventof(state, status="running", sequence=1)
    decision = core.decide(state, running, now=NOW)
    assert taskof(decision.state).state is TaskState.RUNNING
    assert taskof(decision.state).last_event_sequence == 1
    completed = core.decide(decision.state, eventof(state), now=NOW)
    for event in (running, eventof(state, status="running", sequence=3), eventof(state, status="failed", sequence=1)):
        ignored = core.decide(completed.state, replace(event, command_id=f"late-{event.command_id}"), now=NOW)
        assert ignored.error is None
        assert ignored.state is completed.state
        assert ignored.actions == ()
    final = core.decide(completed.state, resultof(state), now=NOW)
    assert final.error is None
    assert len(final.actions) == 1


@pytest.mark.parametrize("field,value", [
    ("request_id", "old-attempt"), ("worker_id", "wrong-worker"),
    ("module_id", "wrong-module"), ("module_version", "2.0.0"),
    ("correlation_id", "wrong-correlation"), ("sequence", 0), ("sequence", True),
    ("occurred_at", datetime(2026, 12, 11)), ("state", "unknown"), ("phase", "process"),
    ("result_message_id", None), ("result_id", ""), ("error_message", "unexpected error"),
])
def test_malformed_completion_events_are_rejected_without_advancing(field, value):
    core, state = queued()
    command = eventof(state)
    command = replace(command, observation=replace(command.observation, state=replace(command.observation.state, **{field: value})))
    rejected = core.decide(state, command, now=NOW)
    assert rejected.error.code == "observation.invalid"
    assert rejected.state is state
    assert rejected.actions == ()


@pytest.mark.parametrize("completion_first", [False, True])
@pytest.mark.parametrize("field", ["result_id", "result_message_id"])
def test_mismatched_result_and_completion_never_unlock_dependencies(completion_first, field):
    core, state = queued()
    result = resultof(state)
    event = eventof(state)
    event = replace(event, observation=replace(event.observation, state=replace(event.observation.state, **{field: "other"})))
    first, second = (event, result) if completion_first else (result, event)
    state = core.decide(state, first, now=NOW).state
    rejected = core.decide(state, second, now=NOW)
    assert rejected.error.code == "observation.invalid"
    assert rejected.state is state
    assert rejected.actions == ()
    assert taskof(state, "consume").state is TaskState.BLOCKED


@pytest.mark.parametrize("field,value", [("schema", "Other"), ("version", "2.0.0"), ("kind", "event"), ("content_type", "text/plain")])
def test_result_must_match_declared_output_contract(field, value):
    core, state = queued()
    command = resultof(state)
    delivery = command.observation.delivery
    payload = replace(delivery.data, meta=replace(delivery.data.meta, **{field: value}))
    command = replace(command, observation=replace(command.observation, delivery=replace(delivery, data=payload)))
    rejected = core.decide(state, command, now=NOW)
    assert rejected.error.code == "observation.invalid"
    assert rejected.state is state


def test_observation_delivery_receipt_must_match_its_request_and_sender():
    core, state = queued()
    command = resultof(state)
    original = command.observation.delivery
    for altered in (
        replace(original, receipt=replace(original.receipt, data_id="wrong-data")),
        replace(original, receipt=replace(original.receipt, status="queued")),
        replace(original, request=replace(original.request, target_id="other-control"), receipt=replace(original.receipt, target_id="other-control")),
        replace(original, request=replace(original.request, sender_id="wrong-worker"), receipt=replace(original.receipt, sender_id="wrong-worker")),
    ):
        rejected = core.decide(state, replace(command, observation=Observation(altered)), now=NOW)
        assert rejected.error.code == "observation.invalid"
        assert rejected.state is state
        assert rejected.actions == ()


def test_unknown_attempt_and_late_events_from_completed_task_cannot_schedule_again():
    core, state = queued()
    ignored = core.decide(state, resultof(state, parent="previous-attempt"), now=NOW)
    assert ignored.state is state
    assert ignored.error is None
    state = core.decide(state, resultof(state), now=NOW).state
    state = core.decide(state, eventof(state), now=NOW).state
    late = eventof(state, status="running", sequence=5)
    ignored = core.decide(state, late, now=NOW)
    assert ignored.error is None
    assert ignored.state is state
    assert ignored.actions == ()


def test_all_dependencies_must_complete_and_submission_sources_dispatch_original_input():
    command = starting()
    first, consume = command.workflow.phases
    other = replace(first, id="parallel", unit=replace(first.unit, worker_id="worker-C"))
    consume = replace(consume, dependencies=("prepare", "parallel"))
    delayed = replace(first, id="delayed", unit=replace(first.unit, worker_id="worker-D"), dependencies=("prepare", "parallel"))
    command = replace(command, workflow=replace(command.workflow, phases=(first, other, consume, delayed)))
    core, initial = dispatching(command)
    state = initial.state
    for action in initial.actions:
        state = core.decide(state, dispatched(state, action), now=NOW).state
    state = core.decide(state, resultof(state), now=NOW).state
    decision = core.decide(state, eventof(state), now=NOW)
    assert decision.actions == ()
    assert taskof(decision.state, "consume").state is TaskState.BLOCKED
    state = core.decide(decision.state, eventof(decision.state, "parallel"), now=NOW).state
    decision = core.decide(state, resultof(state, "parallel"), now=NOW)
    assert decision.error is None
    assert [action.phase_id for action in decision.actions] == ["consume", "delayed"]
    assert isinstance(decision.actions[0], Transfer)
    assert isinstance(decision.actions[1], Dispatch)
    assert decision.actions[0].data is taskof(decision.state).result
    assert decision.actions[1].data is command.data


def test_cancellation_feedback_without_cancellation_intent_is_rejected():
    core, initial = dispatching()
    outcome = replace(dispatched(initial.state, initial.actions[0]), outcome="cancelled", receipt=None)
    rejected = core.decide(initial.state, outcome, now=NOW)
    assert rejected.error.code == "outcome.invalid"
    assert rejected.state is initial.state
