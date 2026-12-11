"""Attempt deadlines and recovery only after confirmed quiescence."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from arch.models.api.state import ExecutionState
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.transfer import Transfer
from arch.tests.cancellation import cancel, stopped
from arch.tests.core import NOW, change_phase, dispatched, dispatching, starting, taskof
from arch.tests.recovery import attempt_event, attempt_result, retry, tick, transport_failure


def configured(*, timeout=10, attempts=2, delay=5, phase=0):
    command = starting()
    definition = change_phase(command.workflow, phase, policy=Policy(attempts, delay, timeout))
    return dispatching(replace(command, workflow=definition))


def accept(core, decision, *, published=NOW, recorded=None):
    action = decision.actions[0]
    attempt = taskof(decision.state, action.phase_id).attempt_number
    command = dispatched(decision.state, action, command_id=f"receipt-{action.phase_id}-{attempt}",
                         message_id=f"transfer-{attempt}" if isinstance(action, Transfer) else None)
    command = replace(command, receipt=replace(command.receipt, occurred_at=published))
    accepted = core.decide(decision.state, command, now=recorded or published)
    assert accepted.error is None
    return accepted.state


def expired(*, attempts=2, delay=5):
    core, initial = configured(attempts=attempts, delay=delay)
    state = accept(core, initial)
    decision = core.decide(state, tick(state), now=NOW + timedelta(seconds=10))
    assert decision.error is None
    return core, state, decision


def test_deadline_begins_at_actual_publication_including_queue_wait_and_late_receipt_recording():
    core, initial = configured()
    assert taskof(initial.state).deadline is None
    waiting = core.decide(initial.state, tick(initial.state), now=NOW + timedelta(days=1))
    assert waiting.state is initial.state
    state = accept(core, initial, recorded=NOW + timedelta(seconds=30))
    assert taskof(state).deadline == NOW + timedelta(seconds=10)
    timedout = core.decide(state, tick(state), now=NOW + timedelta(seconds=30))
    assert taskof(timedout.state).state is TaskState.TIMING_OUT
    assert len(timedout.actions) == 1 and isinstance(timedout.actions[0], Stop)


def test_disabled_timeout_never_arms_or_expires():
    core, initial = configured(timeout=None)
    state = accept(core, initial)
    state = core.decide(state, attempt_event(state, status="running", sequence=1), now=NOW).state
    assert taskof(state).deadline is None
    later = core.decide(state, tick(state), now=NOW + timedelta(days=365))
    assert later.state is state
    assert later.actions == ()


def test_running_results_and_replayed_receipts_do_not_extend_deadline():
    core, initial = configured()
    state = accept(core, initial)
    deadline = taskof(state).deadline
    receipt = dispatched(state, initial.actions[0], command_id="repeat-receipt")
    replay = core.decide(state, receipt, now=NOW + timedelta(seconds=4))
    assert replay.state is state
    state = core.decide(state, attempt_event(state, status="running", sequence=1), now=NOW + timedelta(seconds=5)).state
    state = core.decide(state, attempt_result(state), now=NOW + timedelta(seconds=9)).state
    assert taskof(state).deadline == deadline
    assert taskof(state).state is TaskState.RUNNING
    pending = core.decide(state, tick(state), now=deadline - timedelta(microseconds=1))
    assert pending.state is state
    assert pending.actions == ()


def test_expiry_returns_one_stop_and_neither_retry_nor_failure_before_quiescence():
    core, state, timedout = expired()
    assert timedout == core.decide(state, tick(state), now=NOW + timedelta(seconds=10))
    assert timedout.state.revision == state.revision + 1
    assert timedout.expected_revision == state.revision
    assert timedout.state.state is ExecutionState.RUNNING
    task = taskof(timedout.state)
    assert task.state is TaskState.TIMING_OUT
    assert task.attempt_number == 1
    assert task.error.code == "computation.timeout" and task.error.retryable
    assert task.retry_at is None
    assert task.deadline == NOW + timedelta(seconds=10)
    assert taskof(timedout.state, "consume").state is TaskState.BLOCKED
    assert len(timedout.actions) == 1 and isinstance(timedout.actions[0], Stop)
    stop = timedout.actions[0]
    assert stop.action_id == task.stop_action_id
    assert stop.request_message_id == task.dispatch_receipt.message_id
    assert stop.target_worker_id == "worker-A"
    rejected = core.decide(timedout.state, retry(timedout.state), now=NOW + timedelta(days=1))
    assert rejected.error.code == "retry.stopping"
    assert rejected.state is timedout.state
    for command in (tick(timedout.state), tick(timedout.state, command_id="later-tick")):
        ignored = core.decide(timedout.state, command, now=NOW + timedelta(days=1))
        assert ignored.state is timedout.state
        assert ignored.actions == ()


def test_confirmed_timeout_retries_after_delay_from_quiescence_with_fresh_attempt_deadline():
    core, previous, timedout = expired()
    stopped_at = NOW + timedelta(seconds=20)
    confirmed = core.decide(timedout.state, stopped(timedout.state, timedout.actions[0]), now=stopped_at)
    assert confirmed.error is None
    assert taskof(confirmed.state).state is TaskState.RETRY_WAIT
    assert taskof(confirmed.state).retry_at == stopped_at + timedelta(seconds=5)
    assert taskof(confirmed.state).deadline is None
    assert taskof(confirmed.state).error.code == "computation.timeout"
    assert confirmed.actions == ()
    duplicate = core.decide(confirmed.state, stopped(confirmed.state, timedout.actions[0], command_id="duplicate-stop"), now=stopped_at)
    assert duplicate.state is confirmed.state
    early = core.decide(confirmed.state, retry(confirmed.state), now=stopped_at + timedelta(seconds=4))
    assert early.error.code == "retry.pending"
    retried = core.decide(confirmed.state, retry(confirmed.state), now=stopped_at + timedelta(seconds=5))
    assert retried.error is None
    assert len(retried.actions) == 1 and isinstance(retried.actions[0], Dispatch)
    assert taskof(retried.state).attempt_number == 2
    assert taskof(retried.state).deadline is None
    assert taskof(retried.state).error is None
    assert taskof(retried.state).dispatch_receipt is None
    assert retried.actions[0].data is previous.input
    assert retried.actions[0].request.message_id != taskof(previous).dispatch_receipt.message_id
    stale = core.decide(retried.state, attempt_result(previous), now=stopped_at)
    assert stale.error is None and stale.state is retried.state
    published = stopped_at + timedelta(seconds=6)
    active = accept(core, retried, published=published)
    assert taskof(active).deadline == published + timedelta(seconds=10)
    assert taskof(previous).dispatch_receipt.message_id in taskof(active).retired_dispatch_ids


def test_exhausted_timeout_finishes_failed_only_after_stop_confirmation():
    core, previous, timedout = expired(attempts=1)
    assert timedout.state.state is ExecutionState.RUNNING
    assert all(not isinstance(action, Finish) for action in timedout.actions)
    confirmed = core.decide(timedout.state, stopped(timedout.state, timedout.actions[0]), now=NOW + timedelta(seconds=11))
    assert confirmed.error is None
    assert confirmed.state.state is ExecutionState.FAILED
    assert taskof(confirmed.state).state is TaskState.FAILED
    assert taskof(confirmed.state).error.code == "computation.timeout"
    assert not confirmed.state.cancellation_requested
    assert len(confirmed.actions) == 1 and isinstance(confirmed.actions[0], Finish)
    assert confirmed.actions[0].state is ExecutionState.FAILED
    assert confirmed.actions[0].error.code == "computation.timeout"
    assert confirmed.actions[0].outputs == ()
    ignored = core.decide(confirmed.state, attempt_result(previous), now=NOW + timedelta(seconds=12))
    assert ignored.state is confirmed.state
    assert ignored.actions == ()


def test_failed_timeout_stop_stays_pending_and_manual_retry_reissues_only_stop():
    core, _, timedout = expired(attempts=1)
    stop = timedout.actions[0]
    error = CoreError("stop.unavailable", "Cannot confirm quiescence")
    failed = core.decide(timedout.state, stopped(timedout.state, stop, error=error), now=NOW + timedelta(seconds=11))
    assert failed.error is None
    assert failed.state.state is ExecutionState.RUNNING
    assert taskof(failed.state).state is TaskState.TIMING_OUT
    assert taskof(failed.state).stop_error is error
    assert failed.actions == ()
    renewed = core.decide(failed.state, retry(failed.state), now=NOW + timedelta(seconds=12))
    assert renewed.error is None
    assert taskof(renewed.state).attempt_number == 1
    assert len(renewed.actions) == 1 and isinstance(renewed.actions[0], Stop)
    assert renewed.actions[0].action_id != stop.action_id
    assert renewed.actions[0].request_message_id == stop.request_message_id
    stale = core.decide(renewed.state, stopped(renewed.state, stop), now=NOW + timedelta(seconds=13))
    assert stale.state is renewed.state
    confirmed = core.decide(renewed.state, stopped(renewed.state, renewed.actions[0]), now=NOW + timedelta(seconds=13))
    assert confirmed.state.state is ExecutionState.FAILED
    assert confirmed.actions[0].error.code == "computation.timeout"


@pytest.mark.parametrize("completion_first", [False, True])
def test_verified_late_completion_settles_timeout_but_never_advances_dependencies(completion_first):
    core, previous, timedout = expired()
    commands = [attempt_result(previous), attempt_event(previous, status="completed")]
    if completion_first:
        commands.reverse()
    first = core.decide(timedout.state, commands[0], now=NOW + timedelta(seconds=11))
    assert first.error is None
    assert taskof(first.state).state is TaskState.TIMING_OUT
    assert first.actions == ()
    settled = core.decide(first.state, commands[1], now=NOW + timedelta(seconds=12))
    assert settled.error is None
    assert taskof(settled.state).state is TaskState.RETRY_WAIT
    assert taskof(settled.state).result is taskof(settled.state).completion is None
    assert taskof(settled.state).error.code == "computation.timeout"
    assert taskof(settled.state).retry_at == NOW + timedelta(seconds=17)
    assert taskof(settled.state, "consume").state is TaskState.BLOCKED
    assert settled.actions == ()


@pytest.mark.parametrize("early", ["result", "completion"])
def test_partial_success_before_timeout_does_not_let_late_counterpart_escape_timeout(early):
    core, initial = configured()
    previous = accept(core, initial)
    commands = [attempt_result(previous), attempt_event(previous, status="completed")]
    if early == "completion":
        commands.reverse()
    state = core.decide(previous, commands[0], now=NOW + timedelta(seconds=9)).state
    timedout = core.decide(state, tick(state), now=NOW + timedelta(seconds=10))
    settled = core.decide(timedout.state, commands[1], now=NOW + timedelta(seconds=11))
    assert settled.error is None
    assert taskof(settled.state).state is TaskState.RETRY_WAIT
    assert taskof(settled.state).error.code == "computation.timeout"
    assert settled.actions == ()


def test_running_then_failure_after_expiry_preserves_timeout_as_retry_cause():
    core, previous, timedout = expired()
    running = core.decide(timedout.state, attempt_event(previous, status="running", sequence=1), now=NOW + timedelta(seconds=11))
    assert running.error is None
    assert taskof(running.state).state is TaskState.TIMING_OUT
    assert running.actions == ()
    settled = core.decide(running.state, attempt_event(previous), now=NOW + timedelta(seconds=12))
    assert settled.error is None
    assert taskof(settled.state).state is TaskState.RETRY_WAIT
    assert taskof(settled.state).error.code == "computation.timeout"
    assert taskof(settled.state).last_event_sequence == 2


def test_success_committed_before_timeout_tick_preserves_completed_phase():
    core, initial = configured()
    state = accept(core, initial)
    state = core.decide(state, attempt_result(state), now=NOW + timedelta(seconds=9)).state
    completed = core.decide(state, attempt_event(state, status="completed"), now=NOW + timedelta(seconds=10))
    assert completed.error is None
    assert taskof(completed.state).state is TaskState.COMPLETED
    assert taskof(completed.state).deadline is None
    assert len(completed.actions) == 1 and isinstance(completed.actions[0], Transfer)
    ignored = core.decide(completed.state, tick(completed.state), now=NOW + timedelta(seconds=100))
    assert ignored.state is completed.state
    assert ignored.actions == ()


def test_transferred_attempt_arms_own_deadline_and_timeout_targets_actual_forwarded_id():
    core, initial = configured(phase=1)
    state = accept(core, initial)
    assert taskof(state).deadline is None
    state = core.decide(state, attempt_result(state), now=NOW).state
    transfer = core.decide(state, attempt_event(state, status="completed"), now=NOW)
    state = accept(core, transfer, published=NOW + timedelta(seconds=3))
    assert taskof(state, "consume").deadline == NOW + timedelta(seconds=13)
    timedout = core.decide(state, tick(state), now=NOW + timedelta(seconds=13))
    stop = timedout.actions[0]
    assert stop.phase_id == "consume"
    assert stop.request_message_id == taskof(state, "consume").dispatch_receipt.message_id
    assert stop.request_message_id != transfer.actions[0].request.message_id
    confirmed = core.decide(timedout.state, stopped(timedout.state, stop), now=NOW + timedelta(seconds=14))
    retried = core.decide(confirmed.state, retry(confirmed.state, "consume"), now=NOW + timedelta(seconds=19))
    assert retried.error is None
    assert len(retried.actions) == 1 and isinstance(retried.actions[0], Transfer)
    assert retried.actions[0].data is transfer.actions[0].data
    assert retried.actions[0].rules is transfer.actions[0].rules


def test_user_cancellation_supersedes_pending_timeout_without_duplicating_stop():
    core, _, timedout = expired()
    pending = core.decide(timedout.state, cancel(timedout.state), now=NOW + timedelta(seconds=11))
    assert pending.error is None
    assert pending.state.cancellation_requested
    assert taskof(pending.state).state is TaskState.CANCELLING
    assert pending.actions == ()
    confirmed = core.decide(pending.state, stopped(pending.state, timedout.actions[0]), now=NOW + timedelta(seconds=12))
    assert confirmed.error is None
    assert confirmed.state.state is ExecutionState.CANCELLED
    assert taskof(confirmed.state).retry_at is None
    assert len(confirmed.actions) == 1 and isinstance(confirmed.actions[0], Finish)
    assert confirmed.actions[0].state is ExecutionState.CANCELLED


def test_tick_handles_due_retry_and_another_expiring_attempt_in_one_decision():
    command = starting()
    first = replace(command.workflow.phases[0], policy=Policy(2, 5))
    other = replace(first, id="parallel", policy=Policy(2, 5, 10))
    core, initial = dispatching(replace(command, workflow=replace(command.workflow, phases=(first, other, command.workflow.phases[1]))))
    state = initial.state
    for action in initial.actions:
        state = accept(core, replace(initial, state=state, actions=(action,)))
    failed = core.decide(state, attempt_event(state), now=NOW + timedelta(seconds=5))
    due = core.decide(failed.state, tick(failed.state), now=NOW + timedelta(seconds=10))
    assert due.error is None
    assert [type(action) for action in due.actions] == [Stop, Dispatch]
    assert [action.phase_id for action in due.actions] == ["parallel", "prepare"]
    assert taskof(due.state).attempt_number == 2
    assert taskof(due.state, "parallel").state is TaskState.TIMING_OUT
    assert due.state.revision == failed.state.revision + 1


def test_permanent_peer_failure_keeps_existing_timeout_stop_but_disables_retry():
    command = starting()
    first = replace(command.workflow.phases[0], policy=Policy(2, 5, 10))
    other = replace(first, id="parallel", policy=Policy())
    core, initial = dispatching(replace(command, workflow=replace(command.workflow, phases=(first, other, command.workflow.phases[1]))))
    prepare = next(action for action in initial.actions if action.phase_id == "prepare")
    state = accept(core, replace(initial, actions=(prepare,)))
    timedout = core.decide(state, tick(state), now=NOW + timedelta(seconds=10))
    failed = core.decide(timedout.state, transport_failure(timedout.state, "parallel", retryable=False), now=NOW + timedelta(seconds=11))
    assert failed.error is None
    assert failed.state.state is ExecutionState.FAILED
    assert taskof(failed.state).state is TaskState.CANCELLING
    assert taskof(failed.state).stop_action_id == timedout.actions[0].action_id
    assert len(failed.actions) == 1 and isinstance(failed.actions[0], Finish)
    confirmed = core.decide(failed.state, stopped(failed.state, timedout.actions[0]), now=NOW + timedelta(seconds=12))
    assert confirmed.state.state is ExecutionState.FAILED
    assert taskof(confirmed.state).state is TaskState.CANCELLED
    assert confirmed.actions == ()


def test_timeout_duration_and_receipt_deadline_overflow_are_structured_errors():
    command = starting()
    command = replace(command, workflow=change_phase(command.workflow, 0, policy=Policy(timeout_seconds=1e300)))
    core, _ = configured()
    invalid = core.decide(None, command, now=NOW)
    assert invalid.error.code == "workflow.invalid"
    assert invalid.state is None
    core, initial = configured()
    receipt = dispatched(initial.state, initial.actions[0])
    receipt = replace(receipt, receipt=replace(receipt.receipt, occurred_at=datetime.max.replace(tzinfo=timezone.utc)))
    invalid = core.decide(initial.state, receipt, now=NOW)
    assert invalid.error.code == "outcome.invalid"
    assert invalid.state is initial.state
    assert invalid.actions == ()


def test_deadline_arithmetic_uses_elapsed_seconds_in_utc():
    core, initial = configured()
    published = NOW.astimezone(timezone(timedelta(hours=1)))
    state = accept(core, initial, published=published)
    assert taskof(state).deadline == NOW + timedelta(seconds=10)
    assert taskof(state).deadline.tzinfo is timezone.utc
