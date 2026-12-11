"""Cancellation intent, publication races and confirmed attempt cleanup."""

from dataclasses import replace
from datetime import timedelta

import pytest

from arch.models.api.state import ExecutionState
from arch.models.orchestrator.cancel import Cancel
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.stop import Stop
from arch.tests.core import NOW, dispatched, dispatching, starting, taskof
from arch.tests.recovery import accept, attempt_event, attempt_result, configured, retry, tick, transport_failure


def cancel(state, command_id="cancel", reason="User stopped generation"):
    return Cancel(command_id, state.request_id, state.correlation_id, reason)


def stopped(state, action, *, command_id=None, error=None):
    return Outcome(command_id or f"stopped-{action.action_id}", state.request_id, state.correlation_id,
                   action.action_id, action.phase_id, "failed" if error is not None else "cancelled", error=error)


def parallel():
    command = starting()
    first, consume = command.workflow.phases
    # Both attempts share one worker: cancellation must still target each message.
    other = replace(first, id="parallel")
    return dispatching(replace(command, workflow=replace(command.workflow, phases=(first, other, consume))))


def test_cancel_records_intent_and_waits_for_confirmation_before_terminal_state():
    core, initial = configured()
    state = accept(core, initial)
    command = cancel(state)
    pending = core.decide(state, command, now=NOW)
    assert pending == core.decide(state, command, now=NOW)
    assert pending.error is None
    assert pending.state.cancellation_requested
    assert pending.state.cancellation_reason == command.reason
    assert pending.expected_revision == state.revision
    assert pending.state.revision == state.revision + 1
    assert pending.state.state is ExecutionState.QUEUED
    assert taskof(pending.state).state is TaskState.CANCELLING
    assert taskof(pending.state, "consume").state is TaskState.CANCELLED
    assert len(pending.actions) == 1 and isinstance(pending.actions[0], Stop)
    action = pending.actions[0]
    assert action.action_id == taskof(pending.state).stop_action_id
    assert action.target_worker_id == "worker-A"
    assert action.request_message_id == taskof(state).dispatch_receipt.message_id
    for duplicate in (command, cancel(pending.state, command_id="new-cancel", reason="Different reason")):
        ignored = core.decide(pending.state, duplicate, now=NOW)
        assert ignored.error is None
        assert ignored.state is pending.state
        assert ignored.actions == ()
    confirmed = core.decide(pending.state, stopped(pending.state, action), now=NOW)
    assert confirmed.error is None
    assert confirmed.state.state is ExecutionState.CANCELLED
    assert all(task.state is TaskState.CANCELLED for task in confirmed.state.tasks)
    assert len(confirmed.actions) == 1 and isinstance(confirmed.actions[0], Finish)
    assert confirmed.actions[0].state is ExecutionState.CANCELLED
    assert confirmed.actions[0].outputs == ()
    assert confirmed.actions[0].error is None
    for late in (stopped(confirmed.state, action), tick(confirmed.state), attempt_result(state), cancel(confirmed.state)):
        ignored = core.decide(confirmed.state, late, now=NOW)
        assert ignored.state is confirmed.state
        assert ignored.actions == ()


def test_one_worker_with_two_attempts_requires_two_independent_stop_confirmations():
    core, initial = parallel()
    state = initial.state
    for action in initial.actions:
        state = accept(core, replace(initial, state=state), action)
    pending = core.decide(state, cancel(state), now=NOW)
    assert [action.phase_id for action in pending.actions] == ["parallel", "prepare"]
    assert {action.target_worker_id for action in pending.actions} == {"worker-A"}
    assert len({action.request_message_id for action in pending.actions}) == 2
    first = core.decide(pending.state, stopped(pending.state, pending.actions[0]), now=NOW)
    assert first.error is None
    assert first.state.state is not ExecutionState.CANCELLED
    assert first.actions == ()
    duplicate = core.decide(first.state, stopped(first.state, pending.actions[0], command_id="duplicate-stop"), now=NOW)
    assert duplicate.state is first.state
    last = core.decide(first.state, stopped(first.state, pending.actions[1]), now=NOW)
    assert last.state.state is ExecutionState.CANCELLED
    assert len(last.actions) == 1 and isinstance(last.actions[0], Finish)


def test_unpublished_dispatch_must_be_withdrawn_before_cancellation_can_finish():
    core, initial = configured()
    pending = core.decide(initial.state, cancel(initial.state), now=NOW)
    assert pending.actions == ()
    assert taskof(pending.state).state is TaskState.DISPATCHING
    command = Outcome("withheld", pending.state.request_id, pending.state.correlation_id,
                      initial.actions[0].action_id, "prepare", "cancelled")
    confirmed = core.decide(pending.state, command, now=NOW)
    assert confirmed.error is None
    assert confirmed.state.state is ExecutionState.CANCELLED
    assert len(confirmed.actions) == 1 and isinstance(confirmed.actions[0], Finish)
    assert taskof(confirmed.state).dispatch_receipt is None


def test_dispatch_receipt_arriving_after_cancel_produces_stop_for_the_actual_message():
    core, initial = configured()
    pending = core.decide(initial.state, cancel(initial.state), now=NOW)
    receipt = dispatched(pending.state, initial.actions[0])
    delivered = core.decide(pending.state, receipt, now=NOW)
    assert delivered.error is None
    assert delivered.state.state is not ExecutionState.CANCELLED
    assert taskof(delivered.state).dispatch_receipt is receipt.receipt
    assert taskof(delivered.state).state is TaskState.CANCELLING
    assert len(delivered.actions) == 1 and isinstance(delivered.actions[0], Stop)
    assert delivered.actions[0].request_message_id == receipt.receipt.message_id
    replay = core.decide(delivered.state, replace(receipt, command_id="duplicate-receipt"), now=NOW)
    assert replay.state is delivered.state
    assert replay.actions == ()


def test_cancelling_a_pending_transfer_waits_for_its_new_message_identity():
    core, initial = configured()
    state = accept(core, initial)
    state = core.decide(state, attempt_result(state), now=NOW).state
    transfer = core.decide(state, attempt_event(state, status="completed"), now=NOW)
    pending = core.decide(transfer.state, cancel(transfer.state), now=NOW)
    assert pending.actions == ()
    assert taskof(pending.state).state is TaskState.COMPLETED
    receipt = dispatched(pending.state, transfer.actions[0], message_id="actual-transfer-id")
    stopping = core.decide(pending.state, receipt, now=NOW)
    assert stopping.error is None
    assert len(stopping.actions) == 1 and isinstance(stopping.actions[0], Stop)
    assert stopping.actions[0].request_message_id == "actual-transfer-id"
    assert stopping.actions[0].request_message_id != transfer.actions[0].request.message_id
    finished = core.decide(stopping.state, stopped(stopping.state, stopping.actions[0]), now=NOW)
    assert finished.state.state is ExecutionState.CANCELLED
    assert finished.actions[0].outputs == ()


def test_dispatch_failure_during_cancellation_does_not_retry_or_replace_cancellation():
    core, initial = configured(attempts=5)
    pending = core.decide(initial.state, cancel(initial.state), now=NOW)
    finished = core.decide(pending.state, transport_failure(pending.state), now=NOW)
    assert finished.error is None
    assert finished.state.state is ExecutionState.CANCELLED
    assert taskof(finished.state).state is TaskState.FAILED
    assert taskof(finished.state).retry_at is None
    assert len(finished.actions) == 1 and isinstance(finished.actions[0], Finish)
    assert finished.actions[0].state is ExecutionState.CANCELLED


def test_retry_wait_is_cancelled_without_stopping_a_finished_attempt():
    core, initial = configured()
    state = accept(core, initial)
    waiting = core.decide(state, attempt_event(state), now=NOW).state
    finished = core.decide(waiting, cancel(waiting), now=NOW)
    assert finished.error is None
    assert finished.state.state is ExecutionState.CANCELLED
    assert len(finished.actions) == 1 and isinstance(finished.actions[0], Finish)
    assert all(task.retry_at is None for task in finished.state.tasks)
    ignored = core.decide(finished.state, tick(finished.state), now=NOW + timedelta(days=1))
    assert ignored.state is finished.state
    rejected = core.decide(finished.state, retry(finished.state), now=NOW + timedelta(days=1))
    assert rejected.error.code == "retry.ineligible"


@pytest.mark.parametrize("completion_first", [False, True])
def test_natural_completion_during_stop_settles_attempt_without_unlocking_dependents(completion_first):
    core, initial = configured()
    state = accept(core, initial)
    pending = core.decide(state, cancel(state), now=NOW)
    commands = [attempt_result(state), attempt_event(state, status="completed")]
    if completion_first:
        commands.reverse()
    first = core.decide(pending.state, commands[0], now=NOW)
    assert first.error is None
    assert taskof(first.state).state is TaskState.CANCELLING
    assert first.actions == ()
    finished = core.decide(first.state, commands[1], now=NOW)
    assert finished.error is None
    assert taskof(finished.state).state is TaskState.COMPLETED
    assert taskof(finished.state, "consume").state is TaskState.CANCELLED
    assert finished.state.state is ExecutionState.CANCELLED
    assert len(finished.actions) == 1 and isinstance(finished.actions[0], Finish)
    assert finished.actions[0].outputs == ()


def test_failure_and_running_events_during_stop_cannot_restart_work():
    core, initial = configured(attempts=5)
    state = accept(core, initial)
    pending = core.decide(state, cancel(state), now=NOW)
    running = core.decide(pending.state, attempt_event(state, status="running", sequence=1), now=NOW)
    assert running.error is None
    assert taskof(running.state).state is TaskState.CANCELLING
    assert running.actions == ()
    finished = core.decide(running.state, attempt_event(state), now=NOW)
    assert finished.error is None
    assert taskof(finished.state).state is TaskState.FAILED
    assert taskof(finished.state).retry_at is None
    assert finished.state.state is ExecutionState.CANCELLED
    assert len(finished.actions) == 1 and isinstance(finished.actions[0], Finish)


def test_failed_stop_preserves_pending_state_and_fresh_cancel_retries_only_that_stop():
    core, initial = parallel()
    state = initial.state
    for action in initial.actions:
        state = accept(core, replace(initial, state=state), action)
    pending = core.decide(state, cancel(state), now=NOW)
    first, other = pending.actions
    error = CoreError("stop.unavailable", "Worker has not confirmed stopping", retryable=True)
    failure = stopped(pending.state, first, error=error)
    failed = core.decide(pending.state, failure, now=NOW)
    assert failed.error is None
    assert failed.actions == ()
    assert taskof(failed.state, first.phase_id).state is TaskState.CANCELLING
    assert taskof(failed.state, first.phase_id).stop_error is error
    assert failed.state.state is not ExecutionState.CANCELLED
    renewed = core.decide(failed.state, cancel(failed.state, command_id="retry-stop"), now=NOW)
    assert renewed.error is None
    assert len(renewed.actions) == 1 and isinstance(renewed.actions[0], Stop)
    renewedstop = renewed.actions[0]
    assert renewedstop.phase_id == first.phase_id
    assert renewedstop.request_message_id == first.request_message_id
    assert renewedstop.action_id != first.action_id
    assert taskof(renewed.state, other.phase_id).stop_action_id == other.action_id
    stale = core.decide(renewed.state, stopped(renewed.state, first), now=NOW)
    assert stale.state is renewed.state
    assert stale.actions == ()
    state = core.decide(renewed.state, stopped(renewed.state, renewedstop), now=NOW).state
    finished = core.decide(state, stopped(state, other), now=NOW)
    assert finished.state.state is ExecutionState.CANCELLED
    assert len(finished.actions) == 1 and isinstance(finished.actions[0], Finish)


@pytest.mark.parametrize("change", [
    lambda outcome, receipt: replace(outcome, error=CoreError("unexpected", "error")),
    lambda outcome, receipt: replace(outcome, receipt=receipt),
    lambda outcome, receipt: replace(outcome, outcome="dispatched", receipt=receipt),
    lambda outcome, receipt: replace(outcome, outcome="failed", error=None),
    lambda outcome, receipt: replace(outcome, correlation_id="other-execution"),
])
def test_stop_confirmation_requires_matching_identity_and_successful_quiescence(change):
    core, initial = configured()
    state = accept(core, initial)
    pending = core.decide(state, cancel(state), now=NOW)
    malformed = change(stopped(pending.state, pending.actions[0]), taskof(state).dispatch_receipt)
    rejected = core.decide(pending.state, malformed, now=NOW)
    assert rejected.error.code in ("outcome.invalid", "request.conflict")
    assert rejected.state is pending.state
    assert rejected.actions == ()


def test_dispatch_action_id_cannot_confirm_stopping_an_already_published_attempt():
    core, initial = configured()
    state = accept(core, initial)
    pending = core.decide(state, cancel(state), now=NOW)
    wrong = Outcome("wrong-stop-identity", state.request_id, state.correlation_id,
                    initial.actions[0].action_id, "prepare", "cancelled")
    rejected = core.decide(pending.state, wrong, now=NOW)
    assert rejected.error.code == "outcome.invalid"
    assert rejected.state is pending.state


@pytest.mark.parametrize("reason", [False, 123, object(), "invalid-\ud800"])
def test_invalid_cancellation_reason_does_not_record_intent(reason):
    core, initial = configured()
    rejected = core.decide(initial.state, cancel(initial.state, reason=reason), now=NOW)
    assert rejected.error.code == "cancel.invalid"
    assert rejected.state is initial.state
    assert rejected.actions == ()


def test_cancel_after_natural_workflow_completion_preserves_success():
    core, initial = configured()
    state = accept(core, initial)
    state = core.decide(state, attempt_result(state), now=NOW).state
    nextphase = core.decide(state, attempt_event(state, status="completed"), now=NOW)
    state = accept(core, nextphase)
    state = core.decide(state, attempt_result(state, "consume"), now=NOW).state
    finished = core.decide(state, attempt_event(state, "consume", status="completed"), now=NOW)
    cancelled = core.decide(finished.state, cancel(finished.state), now=NOW)
    assert cancelled.error is None
    assert cancelled.state is finished.state
    assert cancelled.state.state is ExecutionState.COMPLETED
    assert not cancelled.state.cancellation_requested
    assert cancelled.actions == ()


def test_workflow_failure_stops_active_peers_and_cleanup_cannot_change_failed_result():
    core, initial = parallel()
    state = initial.state
    for action in initial.actions:
        state = accept(core, replace(initial, state=state), action)
    failed = core.decide(state, attempt_event(state), now=NOW)
    assert failed.error is None
    assert failed.state.state is ExecutionState.FAILED
    assert [type(action) for action in failed.actions] == [Stop, Finish]
    stop, finish = failed.actions
    assert stop.phase_id == "parallel"
    assert finish.error.code == "ExampleError"
    assert taskof(failed.state, "parallel").state is TaskState.CANCELLING
    assert taskof(failed.state, "consume").state is TaskState.CANCELLED
    confirmed = core.decide(failed.state, stopped(failed.state, stop), now=NOW)
    assert confirmed.error is None
    assert confirmed.state.state is ExecutionState.FAILED
    assert taskof(confirmed.state, "parallel").state is TaskState.CANCELLED
    assert confirmed.actions == ()
    cancelled = core.decide(confirmed.state, cancel(confirmed.state), now=NOW)
    assert cancelled.state is confirmed.state
    assert not cancelled.state.cancellation_requested


def test_failed_workflow_still_handles_late_publication_and_failed_stop_recovery():
    core, initial = parallel()
    failed = core.decide(initial.state, transport_failure(initial.state, retryable=False), now=NOW)
    assert failed.state.state is ExecutionState.FAILED
    assert len(failed.actions) == 1 and isinstance(failed.actions[0], Finish)
    parallel_action = next(action for action in initial.actions if action.phase_id == "parallel")
    delivered = core.decide(failed.state, dispatched(failed.state, parallel_action), now=NOW)
    assert delivered.error is None
    assert delivered.state.state is ExecutionState.FAILED
    assert len(delivered.actions) == 1 and isinstance(delivered.actions[0], Stop)
    stop = delivered.actions[0]
    failedstop = core.decide(delivered.state, stopped(delivered.state, stop, error=CoreError("stop.failed", "error")), now=NOW)
    renewed = core.decide(failedstop.state, cancel(failedstop.state, command_id="retry-cleanup"), now=NOW)
    assert renewed.state.state is ExecutionState.FAILED
    assert not renewed.state.cancellation_requested
    assert len(renewed.actions) == 1 and isinstance(renewed.actions[0], Stop)
    confirmed = core.decide(renewed.state, stopped(renewed.state, renewed.actions[0]), now=NOW)
    assert confirmed.error is None
    assert confirmed.state.state is ExecutionState.FAILED
    assert confirmed.actions == ()


def test_natural_peer_completion_during_failed_cleanup_never_emits_another_finish():
    core, initial = parallel()
    state = initial.state
    for action in initial.actions:
        state = accept(core, replace(initial, state=state), action)
    failed = core.decide(state, attempt_event(state), now=NOW)
    current = core.decide(failed.state, attempt_result(state, "parallel"), now=NOW)
    assert current.error is None
    assert current.actions == ()
    completed = core.decide(current.state, attempt_event(state, "parallel", status="completed"), now=NOW)
    assert completed.error is None
    assert completed.state.state is ExecutionState.FAILED
    assert taskof(completed.state, "parallel").state is TaskState.COMPLETED
    assert completed.actions == ()
    late = core.decide(completed.state, stopped(completed.state, failed.actions[0]), now=NOW)
    assert late.state is completed.state
