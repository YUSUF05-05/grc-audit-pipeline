"""Supervisor/runner contract checks; backend behavior lives in lifecycle.py."""

from __future__ import annotations

import ast
import inspect
from dataclasses import FrozenInstanceError, fields, replace
from pathlib import Path
from typing import get_type_hints

import pytest

from arch.interfaces.runner import RunnerInterface
from arch.interfaces.supervisor import SupervisorInterface
from arch.interfaces.worker import WorkerInterface
from arch.models.dispatcher.evidence import Evidence
from arch.models.message.delivery import Delivery
from arch.models.supervisor.attempt import Attempt
from arch.models.supervisor.binding import Binding
from arch.models.supervisor.error import SupervisorError
from arch.models.supervisor.registration import Registration
from arch.models.supervisor.state import WorkerState
from arch.models.supervisor.status import WorkerStatus
from arch.tests.cancellation import cancel, stopped
from arch.tests.core import NOW, dispatched, eventof, queued, resultof, starting
from arch.tests.timeouts import expired


def registration():
    phase = starting().workflow.phases[0]
    return Registration(phase.unit, "control", phase.rules.meta.schema, phase.rules.meta.version)


def test_supervisor_and_runner_ports_are_async_and_use_existing_message_contracts():
    for name in ("register", "bind", "ensure", "stop", "status", "attempt"):
        method = getattr(SupervisorInterface, name)
        assert inspect.iscoroutinefunction(method)
        get_type_hints(method)
    for name in ("run", "cancel", "inspect"):
        method = getattr(RunnerInterface, name)
        assert inspect.iscoroutinefunction(method)
        get_type_hints(method)
    assert get_type_hints(SupervisorInterface.register)["communication"] is WorkerInterface
    assert get_type_hints(SupervisorInterface.bind)["binding"] is Binding
    assert get_type_hints(RunnerInterface.run)["delivery"] is Delivery
    assert get_type_hints(RunnerInterface.run)["binding"] is Binding
    assert get_type_hints(RunnerInterface.run)["return"] is Attempt
    assert get_type_hints(RunnerInterface)["registration"] is Registration


def test_registration_keeps_serializable_contract_data_separate_from_runner_factory():
    value = registration()
    assert {field.name for field in fields(value)} == {
        "computation", "reply_worker_id", "rules_schema", "rules_version",
    }
    assert "factory" in inspect.signature(SupervisorInterface.register).parameters
    assert value.computation == starting().workflow.phases[0].unit
    with pytest.raises(FrozenInstanceError):
        value.reply_worker_id = "another-route"


@pytest.mark.parametrize("model", [Registration, Binding, WorkerStatus, Attempt, SupervisorError])
def test_supervisor_model_annotations_resolve_without_runtime_implementations(model):
    assert get_type_hints(model)


def test_binding_uses_actual_transfer_header_and_pinned_rules_without_domain_decoding():
    core, state = queued()
    state = core.decide(state, resultof(state), now=NOW).state
    forwarding = core.decide(state, eventof(state), now=NOW)
    action = forwarding.actions[0]
    outcome = dispatched(forwarding.state, action, message_id="actual-transfer-message")
    actual = replace(action.request, message_id=outcome.receipt.message_id, parent_id=action.request.message_id)
    binding = Binding(state.request_id, action.action_id, actual, action.rules)
    assert binding.request.message_id != action.request.message_id
    assert binding.request.parent_id == action.request.message_id
    assert binding.request.target_id == action.target_worker_id
    assert binding.rules is action.rules
    assert binding.rules.reference is not None
    accepted = core.decide(forwarding.state, outcome, now=NOW)
    assert accepted.error is None
    assert next(task for task in accepted.state.tasks if task.phase_id == action.phase_id).dispatch_receipt.message_id == binding.request.message_id
    with pytest.raises(FrozenInstanceError):
        binding.rules = None


def test_attempt_activity_is_distinct_from_worker_lifecycle_and_other_backlog():
    cancelled = Attempt("worker-A", "message-A", "cancelled", True, "instance-1")
    busy = WorkerStatus("worker-A", WorkerState.BUSY, "instance-1", "message-B")
    assert cancelled.worker_id == busy.worker_id
    assert cancelled.instance_id == busy.instance_id
    assert cancelled.message_id != busy.active_message_id
    assert cancelled.quiescent
    idle = WorkerStatus("worker-A", WorkerState.IDLE, "instance-1")
    assert idle.instance_id == busy.instance_id and idle.active_message_id is None
    registered = WorkerStatus("worker-A", WorkerState.REGISTERED)
    assert registered.instance_id is None


def test_cancellation_in_progress_and_unknown_tracking_do_not_claim_quiescence():
    cancelling = Attempt("worker-A", "message", "cancelling", instance_id="instance-1")
    unknown = Attempt("worker-A", "message", "unknown")
    assert not cancelling.quiescent and not unknown.quiescent
    assert unknown.instance_id is None
    with pytest.raises(FrozenInstanceError):
        cancelling.quiescent = True


@pytest.mark.parametrize("cause", ["cancel", "timeout"])
def test_quiescent_attempt_evidence_does_not_choose_the_workflow_terminal_outcome(cause):
    if cause == "timeout":
        core, _, pending = expired(attempts=1)
    else:
        core, state = queued()
        pending = core.decide(state, cancel(state), now=NOW)
    action = pending.actions[0]
    attempt = Attempt(action.target_worker_id, action.request_message_id, "completed", True, "instance-1")
    assert attempt.message_id == action.request_message_id and attempt.quiescent
    evidence = Evidence(pending.state.request_id, action.action_id, 1, "stopped")
    decision = core.decide(pending.state, stopped(pending.state, action), now=NOW)
    assert decision.error is None
    assert evidence.kind == "stopped"
    assert decision.state.state.value == ("failed" if cause == "timeout" else "cancelled")


def test_protocol_presence_does_not_prove_lazy_startup_or_thread_quiescence():
    async def unsupported(*args, **kwargs):
        raise NotImplementedError("Test-only contract shape")

    supervisor = type("SupervisorShape", (), {name: unsupported for name in ("register", "bind", "ensure", "stop", "status", "attempt")})
    runner = type("RunnerShape", (), {"registration": registration(), "instance_id": "instance-1", **{name: unsupported for name in ("run", "cancel", "inspect")}})
    assert isinstance(supervisor(), SupervisorInterface)
    assert isinstance(runner(), RunnerInterface)
    assert not isinstance(object(), SupervisorInterface)


def test_supervisor_contract_sources_import_no_backend_worker_database_or_scheduler():
    root = Path(__file__).resolve().parents[1]
    paths = [root / "interfaces/supervisor.py", root / "interfaces/runner.py", *(root / "models/supervisor").glob("*.py")]
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(("arch.backend", "backend.", "asyncio", "sqlite3", "socket")), path
            elif isinstance(node, ast.Import):
                assert not any(alias.name.startswith(("asyncio", "sqlite3", "socket")) for alias in node.names), path
