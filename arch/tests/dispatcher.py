"""Dispatcher/effect contract checks; backend behavior lives in execution.py."""

from __future__ import annotations

import ast
import inspect
from dataclasses import FrozenInstanceError, fields, replace
from datetime import timedelta
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

from arch.interfaces.dispatcher import DispatcherInterface
from arch.interfaces.effect import EffectInterface
from arch.models.api.state import ExecutionState
from arch.models.dispatcher.configuration import DispatcherConfig
from arch.models.dispatcher.error import DispatchError
from arch.models.dispatcher.evidence import Evidence
from arch.models.dispatcher.result import Execution
from arch.models.orchestrator.progress import TaskState
from arch.models.runtime.result import Coordination
from arch.models.storage.commit import Commit
from arch.models.storage.completion import Completion
from arch.models.storage.lease import Lease
from arch.models.storage.record import Record
from arch.models.storage.status import ActionState
from arch.models.storage.transaction import Transaction
from arch.tests.cancellation import cancel, stopped
from arch.tests.core import NOW, dispatched, dispatching, eventof, queued, resultof, taskof
from arch.tests.timeouts import expired


def claimed(state, action, generation=1, mode="execute"):
    ownership = Lease(state.request_id, action.action_id, "executor-A", generation,
                      f"token-{generation}", NOW, NOW + timedelta(seconds=60), mode)
    return Record(state.request_id, action, state.revision, 0, NOW,
                  ActionState.CLAIMED, generation, ownership)


def coordinated(state, decision, completion):
    receipt = Commit("transaction", state.request_id, decision.state.revision,
                     tuple(action.action_id for action in decision.actions), completion.lease.action_id, NOW)
    return Coordination("committed", state.request_id, decision=decision, receipt=receipt)


def test_ports_are_async_and_keep_execution_and_reconciliation_explicit():
    for port, names in ((DispatcherInterface, ("step", "recover")), (EffectInterface, ("execute", "reconcile"))):
        for name in names:
            assert inspect.iscoroutinefunction(getattr(port, name))
            hints = get_type_hints(getattr(port, name))
            assert hints["return"] is (Execution if port is DispatcherInterface else Evidence)
    assert get_type_hints(DispatcherInterface.recover)["execution"] is Execution
    assert get_type_hints(EffectInterface.execute)["record"] is Record
    assert len(inspect.signature(DispatcherInterface.step).parameters) == 1


def test_protocol_presence_checks_do_not_imply_delivery_or_durability_guarantees():
    async def unsupported(*args, **kwargs):
        raise NotImplementedError("Test-only structural shape")

    effects = type("EffectShape", (), {name: unsupported for name in ("execute", "reconcile")})
    dispatcher = type("DispatcherShape", (), {name: unsupported for name in ("step", "recover")})
    assert isinstance(effects(), EffectInterface)
    assert isinstance(dispatcher(), DispatcherInterface)
    assert not isinstance(object(), DispatcherInterface)


@pytest.mark.parametrize("model", [DispatcherConfig, DispatchError, Evidence, Execution])
def test_dispatcher_model_annotations_resolve_without_backend_dependencies(model):
    assert get_type_hints(model)


def test_configuration_identifies_executor_ownership_without_workflow_routing():
    assert {field.name for field in fields(DispatcherConfig)} == {"owner_id", "lease_seconds"}
    configuration = DispatcherConfig("executor-A")
    assert configuration.lease_seconds == 30.0
    with pytest.raises(FrozenInstanceError):
        configuration.owner_id = "worker-target"


def test_dispatch_evidence_fits_atomic_completion_without_claiming_computation_is_finished():
    core, initial = dispatching()
    record = claimed(initial.state, initial.actions[0])
    outcome = dispatched(initial.state, record.action)
    evidence = Evidence(record.request_id, record.action.action_id, record.lease.generation,
                        "dispatched", receipt=outcome.receipt)
    decision = core.decide(initial.state, outcome, now=NOW)
    completion = Completion(record.lease, outcome)
    execution = Execution("completed", record, evidence, completion, coordinated(initial.state, decision, completion))
    assert execution.coordination.receipt.completed_action_id == record.action.action_id
    assert execution.completion.outcome.receipt is evidence.receipt
    assert taskof(decision.state).state is TaskState.QUEUED
    assert decision.state.state is not ExecutionState.COMPLETED


def test_transfer_evidence_preserves_original_input_and_actual_forwarded_message_identity():
    core, state = queued()
    state = core.decide(state, resultof(state), now=NOW).state
    forwarding = core.decide(state, eventof(state), now=NOW)
    record = claimed(forwarding.state, forwarding.actions[0], generation=2, mode="reconcile")
    outcome = dispatched(forwarding.state, record.action, message_id="actual-transfer-message")
    evidence = Evidence(record.request_id, record.action.action_id, record.lease.generation,
                        "dispatched", receipt=outcome.receipt)
    accepted = core.decide(forwarding.state, outcome, now=NOW)
    assert accepted.error is None
    assert taskof(accepted.state, "consume").dispatch_receipt.message_id == evidence.receipt.message_id
    assert evidence.receipt.message_id != record.action.request.message_id
    assert record.action.data is taskof(state).result
    assert record.claim_number == 2
    assert taskof(accepted.state, "consume").attempt_number == 1


@pytest.mark.parametrize("cause", ["cancellation", "timeout"])
def test_stopped_evidence_uses_same_feedback_without_deciding_workflow_outcome(cause):
    if cause == "timeout":
        core, _, pending = expired(attempts=1)
    else:
        core, state = queued()
        pending = core.decide(state, cancel(state), now=NOW)
    record = claimed(pending.state, pending.actions[0])
    evidence = Evidence(record.request_id, record.action.action_id, record.lease.generation, "stopped")
    outcome = stopped(pending.state, record.action)
    decision = core.decide(pending.state, outcome, now=NOW)
    completion = Completion(record.lease, outcome)
    result = Execution("completed", record, evidence, completion, coordinated(pending.state, decision, completion))
    assert result.completion.outcome.outcome == "cancelled"
    assert decision.state.state is (ExecutionState.FAILED if cause == "timeout" else ExecutionState.CANCELLED)
    assert evidence.receipt is evidence.error is None


def test_finish_projection_needs_no_invented_phase_outcome():
    core, state = queued()
    pending = core.decide(state, cancel(state), now=NOW)
    final = core.decide(pending.state, stopped(pending.state, pending.actions[0]), now=NOW)
    record = claimed(final.state, final.actions[0])
    evidence = Evidence(record.request_id, record.action.action_id, record.lease.generation, "projected")
    completion = Completion(record.lease)
    receipt = Commit("projection", record.request_id, final.state.revision, (), record.action.action_id, NOW)
    result = Execution("completed", record, evidence, completion, Coordination("committed", record.request_id, receipt=receipt))
    assert result.completion.outcome is None
    assert result.coordination.decision is None
    assert result.coordination.receipt.revision == final.state.revision


def test_effect_uncertainty_and_commit_uncertainty_preserve_different_recovery_information():
    core, initial = dispatching()
    record = claimed(initial.state, initial.actions[0])
    uncertain = Evidence(record.request_id, record.action.action_id, record.lease.generation, "uncertain")
    effect_pending = Execution("pending", record, uncertain)
    assert effect_pending.completion is effect_pending.coordination is None
    outcome = dispatched(initial.state, record.action)
    evidence = replace(uncertain, kind="dispatched", receipt=outcome.receipt)
    decision = core.decide(initial.state, outcome, now=NOW)
    completion = Completion(record.lease, outcome)
    transaction = Transaction("uncertain-commit", record.request_id, decision, completion)
    coordination = Coordination("pending", record.request_id, decision=decision, transaction=transaction)
    commit_pending = Execution("pending", record, evidence, completion, coordination)
    assert commit_pending.coordination.transaction.completion is completion
    assert commit_pending.completion.outcome.receipt is evidence.receipt
    assert commit_pending.completion.outcome.command_id == outcome.command_id
    with pytest.raises(FrozenInstanceError):
        evidence.receipt = None


def test_contract_vocabulary_has_explicit_absence_and_uncertainty_instead_of_false_success():
    assert set(get_args(get_type_hints(Evidence)["kind"])) == {
        "dispatched", "stopped", "projected", "failed", "absent", "uncertain",
    }
    assert set(get_args(get_type_hints(Execution)["status"])) == {
        "idle", "completed", "released", "pending", "rejected",
    }
    assert get_type_hints(Evidence)["fenced"] is bool


def test_dispatcher_contracts_import_no_backend_worker_storage_or_legacy_runtime():
    root = Path(__file__).resolve().parents[1]
    paths = [root / "interfaces/dispatcher.py", root / "interfaces/effect.py", *(root / "models/dispatcher").glob("*.py")]
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith(("arch.backend", "backend.", "sqlite3", "asyncio", "socket")), path
            elif isinstance(node, ast.Import):
                assert not any(alias.name.startswith(("sqlite3", "asyncio", "socket")) for alias in node.names), path
