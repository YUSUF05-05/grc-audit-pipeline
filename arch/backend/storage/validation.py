"""Persistence boundary validation; data models contain no behavior."""

from __future__ import annotations

from datetime import datetime, timezone

from arch.backend.orchestrator import validation as values
from arch.models.api.state import ExecutionState
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.transfer import Transfer


def duration(now, seconds):
    values.clock(now)
    if type(seconds) not in (int, float) or seconds <= 0:
        raise ValueError("Lease duration must be positive.")
    result = values.delayed(now, seconds)
    if result <= now:
        raise ValueError("Lease duration must be representable and positive.")
    return result


def timestamp(value: datetime) -> str:
    values.clock(value)
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def lease(value):
    for field in ("request_id", "action_id", "owner_id", "token"):
        values.text(getattr(value, field), field)
    if type(value.generation) is not int or value.generation < 1 or value.mode not in ("execute", "reconcile"):
        raise ValueError("Invalid lease generation/mode.")
    values.clock(value.acquired_at)
    values.clock(value.expires_at)
    if value.expires_at <= value.acquired_at:
        raise ValueError("Lease expiration must follow acquisition.")


def state(value):
    values.text(value.request_id, "request_id")
    values.text(value.correlation_id, "correlation_id")
    if type(value.revision) is not int or value.revision < 1:
        raise ValueError("Stored revision must be a positive integer.")
    values.envelope(value.input, "input")
    values.workflow(value.workflow, value.input)
    values.identifiers(value.seen_commands, "seen_commands")
    values.identifiers(value.seen_messages, "seen_messages")
    phases = {phase.id for phase in value.workflow.phases}
    if {task.phase_id for task in value.tasks} != phases or len(value.tasks) != len(phases):
        raise ValueError("Execution tasks must identify each workflow phase exactly once.")
    values.identifiers(tuple(task.id for task in value.tasks), "task IDs")
    for task in value.tasks:
        if type(task.attempt_number) is not int or task.attempt_number < 0 or task.last_event_sequence < 0:
            raise ValueError("Invalid task attempt/sequence.")
        values.identifiers(task.retired_dispatch_ids, "retired dispatch IDs")
        for field in ("dispatch_action_id", "result_message_id", "stop_action_id"):
            if getattr(task, field) is not None:
                values.text(getattr(task, field), field)
        for item in (task.error, task.stop_error):
            if item is not None:
                values.error(item)
        if task.dispatch_receipt is not None:
            values.receipt(task.dispatch_receipt)
        if task.result is not None:
            values.envelope(task.result, "task.result")
    if value.cancellation_reason is not None:
        value.cancellation_reason.encode("utf-8")


def decision(value, current, request_id):
    values.text(value.command_id, "command_id")
    if value.error is not None or value.state is None:
        raise ValueError("A rejected/absent core state cannot be committed.")
    state(value.state)
    if value.state.request_id != request_id:
        raise ValueError("Transaction and state request IDs differ.")
    if value.expected_revision is not None and (type(value.expected_revision) is not int or value.expected_revision < 1):
        raise ValueError("Invalid expected revision.")
    if current is None:
        if value.state.revision != 1:
            raise ValueError("Initial revision must be 1.")
    elif value.state == current:
        if value.actions:
            raise ValueError("An unchanged state cannot publish new actions.")
    else:
        if value.state.revision != current.revision + 1:
            raise ValueError("Changed state must advance exactly one revision.")
        if (value.state.correlation_id, value.state.workflow, value.state.input) != (
            current.correlation_id, current.workflow, current.input,
        ):
            raise ValueError("Correlation, workflow and original input are immutable.")
        if {(task.phase_id, task.id) for task in value.state.tasks} != {(task.phase_id, task.id) for task in current.tasks}:
            raise ValueError("Logical task identities are immutable.")
    values.identifiers(tuple(action.action_id for action in value.actions), "action IDs")
    for item in value.actions:
        action(item, value.state)


def action(value, snapshot):
    values.text(value.action_id, "action_id")
    if isinstance(value, Finish):
        if value.state not in (ExecutionState.COMPLETED, ExecutionState.FAILED, ExecutionState.CANCELLED) or value.state is not snapshot.state:
            raise ValueError("Finish must match a terminal execution state.")
        tasks = {task.phase_id: task for task in snapshot.tasks}
        expected = tuple(tasks[phase].result for phase in snapshot.workflow.outputs) if value.state is ExecutionState.COMPLETED else ()
        if value.outputs != expected:
            raise ValueError("Finish outputs do not match the selected completed results.")
        if value.state is ExecutionState.FAILED:
            values.error(value.error)
            if not any(task.state is TaskState.FAILED and task.error == value.error for task in snapshot.tasks):
                raise ValueError("Failed Finish has no matching failed task.")
        elif value.error is not None:
            raise ValueError("Successful/cancelled Finish cannot contain an error.")
        return
    values.text(value.phase_id, "phase_id")
    phase = next((phase for phase in snapshot.workflow.phases if phase.id == value.phase_id), None)
    if phase is None:
        raise ValueError("Action identifies an unknown phase.")
    task = next(task for task in snapshot.tasks if task.phase_id == value.phase_id)
    if value.target_worker_id != phase.unit.worker_id:
        raise ValueError("Action target differs from its phase worker.")
    if isinstance(value, Stop):
        if (task.state not in (TaskState.CANCELLING, TaskState.TIMING_OUT) or task.stop_action_id != value.action_id
                or task.dispatch_receipt is None or task.dispatch_receipt.message_id != value.request_message_id):
            raise ValueError("Stop does not identify the active stopping attempt.")
        return
    if task.state is not TaskState.DISPATCHING or task.dispatch_action_id != value.action_id:
        raise ValueError("Dispatch action does not match its active task.")
    values.envelope(value.data, "action.data")
    values.envelope(value.rules, "action.rules")
    for field in ("message_id", "correlation_id", "operation", "sender_id", "target_id", "data_id"):
        values.text(getattr(value.request, field), field)
    if value.request.parent_id is not None:
        values.text(value.request.parent_id, "parent_id")
    if (value.request.correlation_id, value.request.target_id, value.request.data_id, value.request.operation, value.rules) != (
        snapshot.correlation_id, value.target_worker_id, value.data.meta.id, phase.unit.module_id, phase.rules,
    ):
        raise ValueError("Dispatch request/rules do not match the phase.")
    if isinstance(value, Dispatch):
        if phase.source.origin != "submission" or value.data != snapshot.input:
            raise ValueError("Dispatch must use the original submission.")
    elif isinstance(value, Transfer):
        source = next((item for item in snapshot.tasks if item.phase_id == phase.source.phase_id), None)
        if (source is None or source.result != value.data or source.result_message_id != value.request.message_id
                or source.dispatch_receipt is None or value.request.parent_id != source.dispatch_receipt.message_id):
            raise ValueError("Transfer does not preserve its upstream result identity.")


def completion(value, record, write, current):
    action = record.action
    if isinstance(action, Finish):
        if value.outcome is not None or write.decision is not None:
            raise ValueError("Finish completion requires no Outcome or Decision.")
        if current is None or current.state is not action.state:
            raise ValueError("Finish no longer matches its execution.")
        return
    outcome = value.outcome
    if outcome is None or write.decision is None or current is None:
        raise ValueError("Phase completion requires its Outcome and core Decision.")
    values.text(outcome.command_id, "outcome.command_id")
    if (outcome.request_id, outcome.correlation_id, outcome.action_id, outcome.phase_id, outcome.command_id) != (
        record.request_id, current.correlation_id, action.action_id, action.phase_id, write.decision.command_id,
    ):
        raise ValueError("Completion feedback identities do not match.")
    if outcome.outcome == "dispatched" and isinstance(action, (Dispatch, Transfer)):
        values.receipt(outcome.receipt)
        receipt = outcome.receipt
        if outcome.error is not None or (receipt.correlation_id, receipt.sender_id, receipt.target_id, receipt.data_id) != (
            current.correlation_id, action.request.sender_id, action.target_worker_id, action.data.meta.id,
        ):
            raise ValueError("Dispatch completion receipt does not match its action.")
        if isinstance(action, Dispatch) and receipt.message_id != action.request.message_id:
            raise ValueError("Dispatch receipt changed its message identity.")
        if isinstance(action, Transfer) and receipt.message_id == action.request.message_id:
            raise ValueError("Transfer receipt must have a new message identity.")
    elif outcome.outcome == "failed":
        values.error(outcome.error)
        if outcome.receipt is not None:
            raise ValueError("Failed effect cannot carry a successful receipt.")
    elif outcome.outcome == "cancelled":
        if outcome.receipt is not None or outcome.error is not None:
            raise ValueError("Cancelled effect cannot carry a receipt/error.")
        if not isinstance(action, Stop) and not (current.cancellation_requested or current.state is ExecutionState.FAILED):
            raise ValueError("Unpublished withdrawal requires workflow shutdown.")
    else:
        raise ValueError("Unsupported feedback for this action type.")
