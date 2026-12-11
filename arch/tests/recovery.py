"""Failure, delayed retry and attempt-isolation decisions; run explicitly."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from arch.models.api.state import ExecutionState
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.retry import Retry
from arch.models.orchestrator.tick import Tick
from arch.models.orchestrator.transfer import Transfer
from arch.tests.core import NOW, change_phase, dispatched, dispatching, eventof, resultof, starting, taskof


def configured(*, attempts=2, delay=5):
    command = starting()
    definition = change_phase(command.workflow, 0, policy=Policy(attempts, delay))
    return dispatching(replace(command, workflow=definition))


def accept(core, decision, action=None):
    action = action or decision.actions[0]
    attempt = taskof(decision.state, action.phase_id).attempt_number
    command = dispatched(
        decision.state, action, command_id=f"sent-{action.phase_id}-{attempt}",
        message_id=f"transferred-{action.phase_id}-{attempt}" if isinstance(action, Transfer) else None,
    )
    result = core.decide(decision.state, command, now=NOW)
    assert result.error is None
    return result.state


def transport_failure(state, phase="prepare", *, retryable=True, command_id=None):
    task = taskof(state, phase)
    return Outcome(
        command_id or f"failed-{phase}-{task.attempt_number}", state.request_id, state.correlation_id,
        task.dispatch_action_id, phase, "failed", error=CoreError("transport.unavailable", "Queue unavailable", retryable),
    )


def attempt_result(state, phase="prepare"):
    command = resultof(state, phase)
    delivery = command.observation.delivery
    suffix = f"-attempt-{taskof(state, phase).attempt_number}"
    payload = replace(delivery.data, meta=replace(delivery.data.meta, id=delivery.data.meta.id + suffix),
                      reference=delivery.data.reference + suffix)
    request = replace(delivery.request, message_id=delivery.request.message_id + suffix, data_id=payload.meta.id)
    receipt = replace(delivery.receipt, message_id=request.message_id, data_id=request.data_id)
    return replace(command, command_id=f"observe-{request.message_id}",
                   observation=replace(command.observation, delivery=replace(delivery, request=request, receipt=receipt, data=payload)))


def attempt_event(state, phase="prepare", *, status="failed", sequence=2):
    command = eventof(state, phase, status=status, sequence=sequence)
    delivery = command.observation.delivery
    suffix = f"-attempt-{taskof(state, phase).attempt_number}"
    payload = replace(delivery.data, meta=replace(delivery.data.meta, id=delivery.data.meta.id + suffix))
    request = replace(delivery.request, message_id=delivery.request.message_id + suffix, data_id=payload.meta.id)
    receipt = replace(delivery.receipt, message_id=request.message_id, data_id=request.data_id)
    lifecycle = command.observation.state
    if status == "completed":
        result = attempt_result(state, phase).observation.delivery
        lifecycle = replace(lifecycle, result_id=result.data.meta.id, result_message_id=result.request.message_id)
    return replace(command, command_id=f"observe-{request.message_id}", observation=replace(
        command.observation, delivery=replace(delivery, request=request, receipt=receipt, data=payload), state=lifecycle,
    ))


def retry(state, phase="prepare", command_id="retry"):
    return Retry(command_id, state.request_id, state.correlation_id, phase)


def tick(state, command_id="tick"):
    return Tick(command_id, state.request_id, state.correlation_id)


def test_retryable_dispatch_failure_records_delay_and_only_due_retry_creates_new_attempt():
    core, initial = configured()
    command = transport_failure(initial.state)
    failed = core.decide(initial.state, command, now=NOW)
    assert failed == core.decide(initial.state, command, now=NOW)
    assert failed.error is None
    assert failed.expected_revision == initial.state.revision
    assert failed.state.revision == initial.state.revision + 1
    assert failed.state.state is ExecutionState.RUNNING
    task = taskof(failed.state)
    assert task.state is TaskState.RETRY_WAIT
    assert task.attempt_number == 1
    assert task.retry_at == NOW + timedelta(seconds=5)
    assert task.error is command.error
    assert failed.actions == ()
    replay = core.decide(failed.state, replace(command, command_id="same-failure"), now=NOW + timedelta(seconds=2))
    assert replay.state is failed.state
    assert replay.actions == ()
    pending = core.decide(failed.state, retry(failed.state), now=NOW + timedelta(seconds=4))
    assert pending.error.code == "retry.pending"
    assert pending.state is failed.state
    assert pending.actions == ()
    due = NOW + timedelta(seconds=5)
    retried = core.decide(failed.state, retry(failed.state), now=due)
    assert retried == core.decide(failed.state, retry(failed.state), now=due)
    assert retried.error is None
    assert len(retried.actions) == 1 and isinstance(retried.actions[0], Dispatch)
    action = retried.actions[0]
    assert action.action_id != initial.actions[0].action_id
    assert action.request.message_id != initial.actions[0].request.message_id
    assert action.data is initial.actions[0].data
    assert action.rules is initial.actions[0].rules
    task = taskof(retried.state)
    assert task.state is TaskState.DISPATCHING
    assert task.attempt_number == 2
    assert task.dispatch_receipt is task.result is task.completion is task.error is task.retry_at is None
    assert task.last_event_sequence == 0
    assert initial.actions[0].request.message_id in task.retired_dispatch_ids
    replay = core.decide(retried.state, retry(retried.state), now=due)
    assert replay.state is retried.state
    assert replay.actions == ()
    refused = core.decide(retried.state, retry(retried.state, command_id="retry-again"), now=due)
    assert refused.error.code == "retry.ineligible"
    assert refused.state is retried.state


@pytest.mark.parametrize("retryable,attempts", [(False, 5), (True, 1)])
def test_nonretryable_or_exhausted_failure_finishes_once_and_cannot_be_resurrected(retryable, attempts):
    core, initial = configured(attempts=attempts)
    failure = transport_failure(initial.state, retryable=retryable)
    finished = core.decide(initial.state, failure, now=NOW)
    assert finished.error is None
    assert finished.state.state is ExecutionState.FAILED
    assert taskof(finished.state).state is TaskState.FAILED
    assert taskof(finished.state).retry_at is None
    assert len(finished.actions) == 1 and isinstance(finished.actions[0], Finish)
    assert finished.actions[0].state is ExecutionState.FAILED
    assert finished.actions[0].error is failure.error
    assert finished.actions[0].outputs == ()
    receipt = dispatched(initial.state, initial.actions[0])
    for late in (failure, receipt, tick(finished.state)):
        ignored = core.decide(finished.state, late, now=NOW + timedelta(days=1))
        assert ignored.error is None
        assert ignored.state is finished.state
        assert ignored.actions == ()
    refused = core.decide(finished.state, retry(finished.state), now=NOW + timedelta(days=1))
    assert refused.error.code == "retry.ineligible"
    assert refused.state is finished.state


def test_attempt_limit_includes_initial_attempt_and_second_failure_emits_terminal_error():
    core, initial = configured(attempts=2, delay=0)
    first = core.decide(initial.state, transport_failure(initial.state), now=NOW)
    second = core.decide(first.state, tick(first.state), now=NOW)
    assert taskof(second.state).attempt_number == 2
    assert second.state.state is ExecutionState.RUNNING
    failed = core.decide(second.state, transport_failure(second.state), now=NOW)
    assert failed.error is None
    assert failed.state.state is ExecutionState.FAILED
    assert taskof(failed.state).attempt_number == 2
    assert len(failed.actions) == 1 and isinstance(failed.actions[0], Finish)
    assert failed.actions[0].error.code == "transport.unavailable"


@pytest.mark.parametrize("phase", ["input", "process", "output"])
def test_failed_computation_obeys_phase_policy_and_preserves_error_and_sequence(phase):
    core, initial = configured()
    state = accept(core, initial)
    event = attempt_event(state)
    event = replace(event, observation=replace(event.observation, state=replace(event.observation.state, phase=phase)))
    failed = core.decide(state, event, now=NOW)
    assert failed.error is None
    task = taskof(failed.state)
    assert task.state is TaskState.RETRY_WAIT
    assert task.last_event_sequence == 2
    assert task.error == CoreError("ExampleError", "failure", True)
    assert task.retry_at == NOW + timedelta(seconds=5)
    assert failed.actions == ()
    assert event.observation.delivery.request.message_id in failed.state.seen_messages
    duplicate = core.decide(failed.state, replace(event, command_id="duplicate-failure"), now=NOW)
    assert duplicate.state is failed.state


def test_default_policy_makes_failed_computation_terminal_without_retry():
    core, initial = configured(attempts=1)
    state = accept(core, initial)
    finished = core.decide(state, attempt_event(state), now=NOW)
    assert finished.error is None
    assert finished.state.state is ExecutionState.FAILED
    assert finished.actions[0].error == CoreError("ExampleError", "failure", True)
    ignored = core.decide(finished.state, attempt_result(state), now=NOW)
    assert ignored.state is finished.state
    assert ignored.actions == ()


def test_retired_attempt_replies_are_ignored_even_before_new_receipt_and_sequences_restart():
    core, initial = configured(delay=0)
    previous = accept(core, initial)
    running = attempt_event(previous, status="running", sequence=1)
    state = core.decide(previous, running, now=NOW).state
    failed = core.decide(state, attempt_event(state), now=NOW)
    retried = core.decide(failed.state, tick(failed.state), now=NOW)
    assert taskof(retried.state).retired_dispatch_ids == (taskof(previous).dispatch_receipt.message_id,)
    old_result = attempt_result(previous)
    old_completion = attempt_event(previous, status="completed")
    for stale in (old_result, old_completion, attempt_event(previous, status="failed", sequence=3)):
        ignored = core.decide(retried.state, stale, now=NOW)
        assert ignored.error is None
        assert ignored.state is retried.state
        assert ignored.actions == ()
    current = accept(core, retried)
    running = core.decide(current, attempt_event(current, status="running", sequence=1), now=NOW)
    assert running.error is None
    assert taskof(running.state).last_event_sequence == 1
    state = core.decide(running.state, attempt_event(current, status="completed"), now=NOW).state
    completed = core.decide(state, attempt_result(current), now=NOW)
    assert completed.error is None
    assert taskof(completed.state).state is TaskState.COMPLETED
    assert len(completed.actions) == 1 and isinstance(completed.actions[0], Transfer)
    assert completed.actions[0].data == attempt_result(current).observation.delivery.data


def test_retry_discards_partial_result_and_late_success_during_retry_wait_has_no_effect():
    core, initial = configured()
    state = accept(core, initial)
    partial = core.decide(state, attempt_result(state), now=NOW).state
    assert taskof(partial).result is not None
    failed = core.decide(partial, attempt_event(state), now=NOW)
    assert failed.error is None
    assert taskof(failed.state).result is None
    assert taskof(failed.state).result_message_id is None
    ignored = core.decide(failed.state, attempt_event(state, status="completed"), now=NOW)
    assert ignored.error is None
    assert ignored.state is failed.state
    assert ignored.actions == ()


def test_failure_cannot_overwrite_a_completion_already_waiting_for_result():
    core, initial = configured()
    state = accept(core, initial)
    pending = core.decide(state, attempt_event(state, status="completed"), now=NOW).state
    rejected = core.decide(pending, attempt_event(state, sequence=3), now=NOW)
    assert rejected.error.code == "observation.invalid"
    assert rejected.state is pending
    assert rejected.actions == ()


def test_retry_of_transferred_input_preserves_source_and_rejects_old_attempt_receipt():
    core, initial = configured(attempts=1)
    state = accept(core, initial)
    state = core.decide(state, attempt_result(state), now=NOW).state
    nextphase = core.decide(state, attempt_event(state, status="completed"), now=NOW)
    source = nextphase.actions[0]
    state = accept(core, nextphase)
    failed = core.decide(state, attempt_event(state, "consume"), now=NOW)
    assert taskof(failed.state, "consume").state is TaskState.RETRY_WAIT
    retried = core.decide(failed.state, retry(failed.state, "consume"), now=NOW)
    assert retried.error is None
    action = retried.actions[0]
    assert isinstance(action, Transfer)
    assert action.data is source.data
    assert action.rules is source.rules
    assert action.request.message_id == source.request.message_id
    assert action.action_id != source.action_id
    stale = core.decide(retried.state, attempt_result(state, "consume"), now=NOW)
    assert stale.error is None
    assert stale.state is retried.state
    bad = dispatched(retried.state, action, command_id="bad-transfer-receipt",
                     message_id=taskof(state, "consume").dispatch_receipt.message_id)
    rejected = core.decide(retried.state, bad, now=NOW)
    assert rejected.error.code == "outcome.invalid"
    assert rejected.state is retried.state
    active = accept(core, retried)
    active = core.decide(active, attempt_result(active, "consume"), now=NOW).state
    finished = core.decide(active, attempt_event(active, "consume", status="completed"), now=NOW)
    assert finished.error is None
    assert finished.state.state is ExecutionState.COMPLETED
    assert len(finished.actions) == 1 and isinstance(finished.actions[0], Finish)


def test_tick_batches_due_retries_deterministically_and_leaves_early_ticks_unapplied():
    command = starting()
    first = replace(command.workflow.phases[0], policy=Policy(3, 5))
    parallel = replace(first, id="parallel", unit=replace(first.unit, worker_id="worker-C"))
    definition = replace(command.workflow, phases=(first, parallel, command.workflow.phases[1]))
    core, initial = dispatching(replace(command, workflow=definition))
    state = initial.state
    for phase in ("prepare", "parallel"):
        decision = core.decide(state, transport_failure(state, phase), now=NOW)
        assert decision.error is None
        state = decision.state
    early = core.decide(state, tick(state), now=NOW + timedelta(seconds=4))
    assert early.state is state
    assert early.actions == ()
    assert "tick" not in early.state.seen_commands
    due = core.decide(state, tick(state), now=NOW + timedelta(seconds=5))
    assert due == core.decide(state, tick(state), now=NOW + timedelta(seconds=5))
    assert due.error is None
    assert [action.phase_id for action in due.actions] == ["parallel", "prepare"]
    assert all(taskof(due.state, phase).attempt_number == 2 for phase in ("parallel", "prepare"))
    assert due.expected_revision == state.revision
    assert due.state.revision == state.revision + 1
    assert core.decide(due.state, tick(due.state), now=NOW + timedelta(seconds=10)).state is due.state


@pytest.mark.parametrize("phase", ["unknown", "", None])
def test_retry_requires_a_known_nonempty_phase(phase):
    core, initial = configured()
    rejected = core.decide(initial.state, retry(initial.state, phase), now=NOW)
    assert rejected.error.code == "retry.invalid"
    assert rejected.state is initial.state


@pytest.mark.parametrize("error", [None, "unavailable", CoreError("", "error"), CoreError("error", None),
                                  CoreError("error", "error", 1), CoreError("error", "invalid-\ud800", True)])
def test_dispatch_failure_requires_a_valid_structured_error(error):
    core, initial = configured()
    command = replace(transport_failure(initial.state), error=error)
    rejected = core.decide(initial.state, command, now=NOW)
    assert rejected.error.code == "outcome.invalid"
    assert rejected.state is initial.state
    assert rejected.actions == ()


def test_failure_outcome_cannot_retry_an_already_delivered_attempt_or_include_a_receipt():
    core, initial = configured()
    state = accept(core, initial)
    rejected = core.decide(state, transport_failure(state), now=NOW)
    assert rejected.error.code == "outcome.invalid"
    assert rejected.state is state
    command = replace(transport_failure(initial.state), receipt=taskof(state).dispatch_receipt)
    rejected = core.decide(initial.state, command, now=NOW)
    assert rejected.error.code == "outcome.invalid"
    assert rejected.state is initial.state


@pytest.mark.parametrize("message", [None, "invalid-\ud800"])
def test_malformed_failure_events_preserve_state(message):
    core, initial = configured()
    state = accept(core, initial)
    event = attempt_event(state)
    event = replace(event, observation=replace(event.observation, state=replace(event.observation.state, error_message=message)))
    rejected = core.decide(state, event, now=NOW)
    assert rejected.error.code == "observation.invalid"
    assert rejected.state is state


def test_empty_exception_message_is_still_a_valid_failure():
    core, initial = configured()
    state = accept(core, initial)
    event = attempt_event(state)
    event = replace(event, observation=replace(event.observation, state=replace(event.observation.state, error_message="")))
    failed = core.decide(state, event, now=NOW)
    assert failed.error is None
    assert taskof(failed.state).error.message == ""


def test_retry_time_uses_elapsed_seconds_and_unrepresentable_delays_are_rejected():
    core, initial = configured(delay=30)
    local = NOW.astimezone(timezone(timedelta(hours=1)))
    failed = core.decide(initial.state, transport_failure(initial.state), now=local)
    assert taskof(failed.state).retry_at == NOW + timedelta(seconds=30)
    assert taskof(failed.state).retry_at.tzinfo is timezone.utc
    rejected = core.decide(initial.state, transport_failure(initial.state), now=datetime.max.replace(tzinfo=timezone.utc))
    assert rejected.error.code == "outcome.invalid"
    assert rejected.state is initial.state
    command = starting()
    command = replace(command, workflow=change_phase(command.workflow, 0, policy=Policy(2, 1e300)))
    rejected = core.decide(None, command, now=NOW)
    assert rejected.error.code == "workflow.invalid"
    assert rejected.state is None
