"""Pure workflow, retry, timeout and confirmed cancellation decisions."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime

from arch.backend.orchestrator import validation
from arch.interfaces.core import Command
from arch.models.api.state import ExecutionState
from arch.models.message.request import Request
from arch.models.orchestrator.cancel import Cancel
from arch.models.orchestrator.decision import Decision
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.error import CoreError
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.observation import Observation
from arch.models.orchestrator.observe import Observe
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.phase import Phase
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.retry import Retry
from arch.models.orchestrator.start import Start
from arch.models.orchestrator.state import State
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.task import Task
from arch.models.orchestrator.tick import Tick
from arch.models.orchestrator.transfer import Transfer


def _identifier(kind: str, *parts: str | int) -> str:
    encoded = json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return f"{kind}-{hashlib.sha256(encoded).hexdigest()}"


class OrchestratorCore:
    """Stateless decision maker; a runtime must commit and execute its actions.

    sender_id is the logical communication identity supplied by runtime. It is
    never a worker instance or queue. Retry/Tick decisions use the supplied clock;
    runtime owns timers, delivery and confirmed stopping of attempts.
    """

    def __init__(self, sender_id: str) -> None:
        validation.text(sender_id, "sender_id")
        self.sender_id = sender_id

    @staticmethod
    def _reject(state: State | None, command: object, code: str, message: str) -> Decision:
        command_id = getattr(command, "command_id", "")
        if not isinstance(command_id, str):
            command_id = ""
        revision = state.revision if isinstance(state, State) and type(state.revision) is int and state.revision >= 0 else None
        return Decision(command_id, revision, state if isinstance(state, State) else None, error=CoreError(code, message))

    def decide(self, state: State | None, command: Command, *, now: datetime) -> Decision:
        if not isinstance(command, (Start, Observe, Cancel, Retry, Tick, Outcome)):
            return self._reject(state, command, "command.unsupported", "Unknown command type.")
        try:
            validation.clock(now)
            for field in ("command_id", "request_id", "correlation_id"):
                validation.text(getattr(command, field), field)
        except (TypeError, ValueError) as exc:
            return self._reject(state, command, "command.invalid", str(exc))
        if state is not None:
            if not isinstance(state, State) or type(state.revision) is not int or state.revision < 0:
                return self._reject(state, command, "state.invalid", "Existing state/revision is invalid.")
            if (state.request_id, state.correlation_id) != (command.request_id, command.correlation_id):
                return self._reject(state, command, "request.conflict", "Command does not identify this execution.")
        if not isinstance(command, Start):
            if state is None:
                return self._reject(state, command, "state.missing", "Start must initialize this execution first.")
            if command.command_id in state.seen_commands:
                return Decision(command.command_id, state.revision, state)
            if isinstance(command, (Outcome, Observe, Tick)) and (
                state.state in (ExecutionState.COMPLETED, ExecutionState.CANCELLED)
                or (isinstance(command, Tick) and state.state is ExecutionState.FAILED)
            ):
                return Decision(command.command_id, state.revision, state)
            if isinstance(command, Outcome):
                return self._outcome(state, command, now)
            if isinstance(command, Observe):
                return self._observe(state, command, now)
            if isinstance(command, Retry):
                return self._retry(state, command, now)
            if isinstance(command, Tick):
                return self._tick(state, command, now)
            if isinstance(command, Cancel):
                return self._cancel(state, command)
        try:
            validation.envelope(command.data, "submission")
            validation.workflow(command.workflow, command.data)
        except (TypeError, ValueError) as exc:
            return self._reject(state, command, "workflow.invalid", str(exc))
        if state is not None:
            if state.workflow != command.workflow or state.input != command.data:
                return self._reject(state, command, "start.conflict", "Request already exists with a different workflow or input.")
            # Acceptance/idempotency replay must never create another delivery.
            return Decision(command.command_id, state.revision, state)

        tasks = []
        actions = []
        definition = command.workflow
        for phase in sorted(definition.phases, key=lambda item: item.id):
            task = Task(
                id=_identifier("task", command.request_id, definition.id, definition.version, phase.id),
                phase_id=phase.id,
                state=TaskState.BLOCKED if phase.dependencies else TaskState.READY,
            )
            if task.state is TaskState.READY:
                # Validated root phases consume the submission.
                action_id = _identifier("dispatch", command.command_id, task.id, 1)
                request = Request(
                    message_id=_identifier("message", action_id),
                    correlation_id=command.correlation_id,
                    operation=phase.unit.module_id,
                    sender_id=self.sender_id,
                    target_id=phase.unit.worker_id,
                    data_id=command.data.meta.id,
                )
                actions.append(Dispatch(action_id, phase.id, phase.unit.worker_id, request, command.data, phase.rules))
                task = replace(task, state=TaskState.DISPATCHING, attempt_number=1, dispatch_action_id=action_id)
            tasks.append(task)
        initialized = State(
            request_id=command.request_id,
            correlation_id=command.correlation_id,
            workflow=definition,
            input=command.data,
            state=ExecutionState.QUEUED,
            tasks=tuple(tasks),
            revision=1,
            seen_commands=(command.command_id,),
        )
        return Decision(command.command_id, None, initialized, tuple(actions))

    def _cancel(self, state: State, command: Cancel) -> Decision:
        try:
            if command.reason is not None:
                if not isinstance(command.reason, str):
                    raise ValueError("Cancellation reason must be a string or None.")
                command.reason.encode("utf-8")
        except ValueError as exc:
            return self._reject(state, command, "cancel.invalid", str(exc))
        if state.state in (ExecutionState.COMPLETED, ExecutionState.CANCELLED):
            return Decision(command.command_id, state.revision, state)
        changes = tuple(replace(task, stop_action_id=None, stop_error=None) for task in state.tasks
                        if task.state in (TaskState.CANCELLING, TaskState.TIMING_OUT) and task.stop_error is not None)
        if not state.cancellation_requested and state.state is not ExecutionState.FAILED:
            state = replace(state, cancellation_requested=True, cancellation_reason=command.reason)
        elif not changes:
            return Decision(command.command_id, state.revision, state)
        # A fresh Cancel may explicitly retry failed stop effects. Failure remains
        # the workflow outcome when cancellation is cleaning up an already-failed run.
        return self._commit(state, command, changes)

    def _stop_outcome(self, state: State, command: Outcome, task: Task, now: datetime) -> Decision:
        if task.state in (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED, TaskState.RETRY_WAIT):
            return Decision(command.command_id, state.revision, state)
        if task.state not in (TaskState.CANCELLING, TaskState.TIMING_OUT):
            raise ValueError("Stop feedback requires an attempt awaiting a stop.")
        if command.receipt is not None:
            raise ValueError("Stop feedback cannot carry a dispatch receipt.")
        if command.outcome == "cancelled":
            if command.error is not None:
                raise ValueError("Confirmed cancellation cannot carry an error.")
            if task.state is TaskState.TIMING_OUT and not state.cancellation_requested and state.state is not ExecutionState.FAILED:
                phase = next(item for item in state.workflow.phases if item.id == task.phase_id)
                updated = self._failure(task, phase, task.error, now)
            else:
                updated = replace(task, state=TaskState.CANCELLED, stop_error=None, deadline=None, retry_at=None,
                                  result=None, result_message_id=None, completion=None)
        elif command.outcome == "failed":
            validation.error(command.error)
            if task.stop_error == command.error:
                return Decision(command.command_id, state.revision, state)
            updated = replace(task, stop_error=command.error)
        else:
            raise ValueError("Stop must report confirmed cancellation or a failure, not dispatch acceptance.")
        return self._commit(state, command, updated)

    def _outcome(self, state: State, command: Outcome, now: datetime) -> Decision:
        try:
            validation.text(command.action_id, "action_id")
            validation.text(command.phase_id, "phase_id")
            if command.outcome not in ("dispatched", "cancelled", "failed"):
                raise ValueError("Unknown action outcome.")
            task = next((item for item in state.tasks if item.phase_id == command.phase_id), None)
            if task is None:
                raise ValueError("Outcome identifies an unknown phase.")
            if task.stop_action_id == command.action_id:
                return self._stop_outcome(state, command, task, now)
            if task.dispatch_action_id != command.action_id:
                return Decision(command.command_id, state.revision, state)
            if task.state in (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED):
                return Decision(command.command_id, state.revision, state)
            stopping = state.cancellation_requested or state.state is ExecutionState.FAILED
            if command.outcome == "cancelled":
                if not stopping or task.state is not TaskState.DISPATCHING or task.dispatch_receipt is not None:
                    raise ValueError("Dispatch cancellation must confirm an unpublished attempt during shutdown.")
                if command.receipt is not None or command.error is not None:
                    raise ValueError("Unpublished cancellation cannot carry a receipt or error.")
                return self._commit(state, command, replace(task, state=TaskState.CANCELLED, deadline=None, retry_at=None))
            phase = next(item for item in state.workflow.phases if item.id == task.phase_id)
            if command.outcome == "failed":
                validation.error(command.error)
                if command.receipt is not None:
                    raise ValueError("Failed dispatch cannot carry a successful receipt.")
                if task.state is TaskState.RETRY_WAIT:
                    return Decision(command.command_id, state.revision, state)
                if task.state is not TaskState.DISPATCHING or task.dispatch_receipt is not None:
                    raise ValueError("Dispatch failure requires an attempt not yet delivered.")
                updated = self._failure(task, phase, command.error, now, allow_retry=not stopping)
                return self._commit(state, command, updated)
            validation.receipt(command.receipt)
            if command.error is not None:
                raise ValueError("Successful dispatch cannot carry an error.")
            source = state.input if phase.source.origin == "submission" else next(
                item.result for item in state.tasks if item.phase_id == phase.source.phase_id
            )
            if source is None:
                raise ValueError("Dispatched phase has no available source result.")
            receipt = command.receipt
            if (receipt.correlation_id, receipt.sender_id, receipt.target_id, receipt.data_id) != (
                state.correlation_id, self.sender_id, phase.unit.worker_id, source.meta.id,
            ):
                raise ValueError("Dispatch receipt does not match the chosen route/input.")
            if phase.source.origin == "submission" and receipt.message_id != _identifier("message", command.action_id):
                raise ValueError("Dispatch receipt does not match the proposed request message.")
            if phase.source.origin == "phase":
                producer = next(item for item in state.tasks if item.phase_id == phase.source.phase_id)
                if receipt.message_id == producer.result_message_id:
                    raise ValueError("Transfer must return a new message ID, distinct from its source.")
            if any(item is not task and item.dispatch_receipt is not None
                   and item.dispatch_receipt.message_id == receipt.message_id for item in state.tasks):
                raise ValueError("Dispatch message ID is already assigned to another task.")
            if any(receipt.message_id in item.retired_dispatch_ids for item in state.tasks):
                raise ValueError("Dispatch message ID belongs to a retired attempt.")
            if task.dispatch_receipt is not None:
                if task.dispatch_receipt != receipt:
                    raise ValueError("Dispatch already has a different receipt.")
                return Decision(command.command_id, state.revision, state)
            if task.state is not TaskState.DISPATCHING:
                raise ValueError("Only a dispatching task may accept its first receipt.")
            deadline = None if stopping or phase.policy.timeout_seconds is None else validation.delayed(
                receipt.occurred_at, phase.policy.timeout_seconds,
            )
        except (TypeError, ValueError) as exc:
            return self._reject(state, command, "outcome.invalid", str(exc))
        updated = replace(task, state=TaskState.QUEUED, dispatch_receipt=receipt, deadline=deadline)
        return self._commit(state, command, updated)

    def _observe(self, state: State, command: Observe, now: datetime) -> Decision:
        try:
            if not isinstance(command.observation, Observation):
                raise ValueError("Observe requires an Observation.")
            delivery = command.observation.delivery
            validation.delivery(delivery, self.sender_id, state.correlation_id)
            request, data = delivery.request, delivery.data
            if request.message_id in state.seen_messages:
                return Decision(command.command_id, state.revision, state)
            if any(request.parent_id in item.retired_dispatch_ids for item in state.tasks):
                return Decision(command.command_id, state.revision, state)
            phases = {phase.id: phase for phase in state.workflow.phases}
            task = next((item for item in state.tasks if item.dispatch_receipt is not None
                         and item.dispatch_receipt.message_id == request.parent_id), None)
            if task is None:
                if any(item.state is TaskState.DISPATCHING and phases[item.phase_id].unit.worker_id == request.sender_id
                       for item in state.tasks):
                    return self._reject(state, command, "dispatch.pending", "Record the dispatch receipt before applying this observation.")
                # A well-formed notification from an unknown/old attempt has no effect.
                return Decision(command.command_id, state.revision, state)
            phase = phases[task.phase_id]
            if request.sender_id != phase.unit.worker_id:
                raise ValueError("Observation sender does not match the active attempt.")
            if task.state in (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED, TaskState.RETRY_WAIT):
                return Decision(command.command_id, state.revision, state)
            if task.state not in (TaskState.QUEUED, TaskState.RUNNING, TaskState.CANCELLING, TaskState.TIMING_OUT):
                raise ValueError("Observation cannot advance this task state.")
            stopping = state.cancellation_requested or state.state is ExecutionState.FAILED
            timed_out = task.state is TaskState.TIMING_OUT and not stopping
            active_state = TaskState.CANCELLING if stopping else TaskState.TIMING_OUT if timed_out else TaskState.RUNNING
            event = command.observation.state
            if request.operation == "computation.state":
                if (data.meta.kind, data.meta.schema, data.meta.version, data.meta.content_type) != (
                    "event", "ComputationState", "1.0.0", "application/json",
                ):
                    raise ValueError("Lifecycle envelope contract does not match ComputationState.")
                validation.lifecycle(event, request, phase.unit)
                if event.sequence <= task.last_event_sequence:
                    return Decision(command.command_id, state.revision, state)
                if task.completion is not None:
                    if event.state == "running":
                        return Decision(command.command_id, state.revision, state)
                    raise ValueError("Task already has a completion notification.")
                if event.state == "failed":
                    # Computation failures follow the phase owner's retry policy;
                    # max_attempts=1 is the default, so retries are opt-in.
                    error = task.error if timed_out else CoreError(event.error_type, event.error_message, retryable=True)
                    failed = self._failure(replace(task, last_event_sequence=event.sequence), phase, error, now,
                                           allow_retry=not stopping)
                    return self._commit(state, command, failed, message_id=request.message_id)
                updated = replace(task, state=active_state, last_event_sequence=event.sequence)
                if event.state == "completed":
                    updated = replace(updated, completion=event)
            elif request.operation == "computation.result":
                if event is not None or (data.meta.kind, data.meta.schema, data.meta.version, data.meta.content_type) != (
                    "result", phase.unit.output_schema, phase.unit.output_version, phase.unit.output_content_type,
                ):
                    raise ValueError("Result envelope does not match the phase output contract.")
                if task.result is not None:
                    raise ValueError("Task already has a different result delivery.")
                known = (state.input, *(item.rules for item in state.workflow.phases),
                         *(item.result for item in state.tasks if item.result is not None))
                if any(item.meta.id == data.meta.id and item != data for item in known):
                    raise ValueError("Result data ID conflicts with an existing envelope.")
                updated = replace(task, state=active_state, result=data, result_message_id=request.message_id)
            else:
                raise ValueError("Observation operation must be computation.state or computation.result.")
            if updated.completion is not None and updated.result is not None:
                if (updated.completion.result_id, updated.completion.result_message_id) != (
                    updated.result.meta.id, updated.result_message_id,
                ):
                    raise ValueError("Completion does not reference the received result delivery.")
                updated = self._failure(updated, phase, task.error, now) if timed_out else replace(
                    updated, state=TaskState.COMPLETED, deadline=None,
                )
        except (TypeError, ValueError) as exc:
            return self._reject(state, command, "observation.invalid", str(exc))
        return self._commit(state, command, updated, message_id=request.message_id)

    @staticmethod
    def _failure(task: Task, phase: Phase, error: CoreError, now: datetime, *, allow_retry: bool = True) -> Task:
        retryable = allow_retry and error.retryable and task.attempt_number < phase.policy.max_attempts
        return replace(
            task, state=TaskState.RETRY_WAIT if retryable else TaskState.FAILED,
            error=error, deadline=None,
            retry_at=validation.delayed(now, phase.policy.retry_delay_seconds) if retryable else None,
            result=None, result_message_id=None, completion=None, stop_error=None,
        )

    def _retry(self, state: State, command: Retry, now: datetime) -> Decision:
        try:
            validation.text(command.phase_id, "phase_id")
        except (TypeError, ValueError) as exc:
            return self._reject(state, command, "retry.invalid", str(exc))
        task = next((item for item in state.tasks if item.phase_id == command.phase_id), None)
        if task is None:
            return self._reject(state, command, "retry.invalid", "Retry identifies an unknown phase.")
        if state.state in (ExecutionState.COMPLETED, ExecutionState.FAILED, ExecutionState.CANCELLED) or state.cancellation_requested:
            return self._reject(state, command, "retry.ineligible", "This execution cannot be retried.")
        phase = next(item for item in state.workflow.phases if item.id == task.phase_id)
        if task.state is TaskState.TIMING_OUT:
            if task.stop_error is None:
                return self._reject(state, command, "retry.stopping", "Timed-out attempt must settle before retrying.")
            # Explicit recovery retries the failed Stop, never a live computation.
            return self._commit(state, command, replace(task, stop_action_id=None, stop_error=None))
        if task.state is not TaskState.RETRY_WAIT or task.error is None or not task.error.retryable or task.attempt_number >= phase.policy.max_attempts:
            return self._reject(state, command, "retry.ineligible", "Phase has no eligible failed attempt.")
        if task.retry_at is None or now < task.retry_at:
            return self._reject(state, command, "retry.pending", "Retry delay has not elapsed.")
        return self._commit(state, command, replace(task, state=TaskState.READY))

    def _tick(self, state: State, command: Tick, now: datetime) -> Decision:
        # No sleeping or timer ownership: runtime invokes Tick when work is due.
        if state.cancellation_requested:
            return Decision(command.command_id, state.revision, state)
        phases = {phase.id: phase for phase in state.workflow.phases}
        changes = []
        for task in state.tasks:
            if task.state in (TaskState.QUEUED, TaskState.RUNNING) and task.deadline is not None and now >= task.deadline:
                error = CoreError("computation.timeout", f"Phase '{task.phase_id}' exceeded its execution timeout.", True)
                changes.append(replace(task, state=TaskState.TIMING_OUT, error=error, retry_at=None,
                                       stop_action_id=None, stop_error=None))
            elif (task.state is TaskState.RETRY_WAIT and task.retry_at is not None and now >= task.retry_at
                  and task.error is not None and task.error.retryable
                  and task.attempt_number < phases[task.phase_id].policy.max_attempts):
                changes.append(replace(task, state=TaskState.READY))
        if not changes:
            return Decision(command.command_id, state.revision, state)
        return self._commit(state, command, tuple(changes))

    def _dispatch(self, state: State, command: Command, phase: Phase, task: Task, tasks: dict[str, Task]) -> tuple[Task, Dispatch | Transfer]:
        source = tasks[phase.source.phase_id] if phase.source.origin == "phase" else None
        data = source.result if source is not None else state.input
        attempt = task.attempt_number + 1
        action_id = _identifier("dispatch", command.command_id, task.id, attempt)
        request = Request(
            message_id=source.result_message_id if source is not None else _identifier("message", action_id),
            correlation_id=state.correlation_id,
            operation=phase.unit.module_id,
            sender_id=self.sender_id,
            target_id=phase.unit.worker_id,
            data_id=data.meta.id,
            parent_id=source.dispatch_receipt.message_id if source is not None else None,
        )
        retired = task.retired_dispatch_ids
        if task.dispatch_receipt is not None:
            retired = (*retired, task.dispatch_receipt.message_id)
        elif task.dispatch_action_id is not None and source is None:
            retired = (*retired, _identifier("message", task.dispatch_action_id))
        prepared = replace(
            task, state=TaskState.DISPATCHING, attempt_number=attempt, dispatch_action_id=action_id,
            dispatch_receipt=None, result=None, result_message_id=None, completion=None,
            last_event_sequence=0, deadline=None, retry_at=None, error=None, retired_dispatch_ids=retired,
            stop_action_id=None, stop_error=None,
        )
        action_type = Transfer if source is not None else Dispatch
        return prepared, action_type(action_id, phase.id, phase.unit.worker_id, request, data, phase.rules)

    def _commit(self, state: State, command: Command, updated: Task | tuple[Task, ...], *, message_id: str | None = None) -> Decision:
        """Advance eligible tasks once; return effects without executing them."""
        changes = {task.id: task for task in (updated if isinstance(updated, tuple) else (updated,))}
        tasks = {task.phase_id: changes.get(task.id, task) for task in state.tasks}
        actions = []
        failed = next((task for task in tasks.values() if task.state is TaskState.FAILED), None)
        failing = state.state is ExecutionState.FAILED or (failed is not None and not state.cancellation_requested)
        stopping = state.cancellation_requested or failing
        for phase in sorted(state.workflow.phases, key=lambda item: item.id):
            task = tasks[phase.id]
            if stopping:
                if task.state is TaskState.TIMING_OUT:
                    task = replace(task, state=TaskState.CANCELLING, deadline=None)
                    tasks[phase.id] = task
                if task.state in (TaskState.BLOCKED, TaskState.READY, TaskState.RETRY_WAIT):
                    tasks[phase.id] = replace(task, state=TaskState.CANCELLED, deadline=None, retry_at=None)
                elif task.state in (TaskState.QUEUED, TaskState.RUNNING) or (
                    task.state is TaskState.CANCELLING and task.stop_action_id is None
                ):
                    # No Stop is possible until runtime returns an actual receipt.
                    if task.dispatch_receipt is not None:
                        action_id = _identifier("stop", command.command_id, task.id, task.attempt_number)
                        tasks[phase.id] = replace(task, state=TaskState.CANCELLING, stop_action_id=action_id,
                                                 stop_error=None, deadline=None, retry_at=None)
                        actions.append(Stop(action_id, phase.id, phase.unit.worker_id, task.dispatch_receipt.message_id))
                # DISPATCHING remains pending: runtime must withdraw publication
                # authoritatively or return its receipt so the next decision stops it.
                continue
            if task.state is TaskState.TIMING_OUT:
                if task.stop_action_id is None:
                    action_id = _identifier("stop", command.command_id, task.id, task.attempt_number)
                    tasks[phase.id] = replace(task, stop_action_id=action_id, stop_error=None)
                    actions.append(Stop(action_id, phase.id, phase.unit.worker_id, task.dispatch_receipt.message_id))
                continue
            if task.state not in (TaskState.BLOCKED, TaskState.READY) or not all(
                tasks[item].state is TaskState.COMPLETED for item in phase.dependencies
            ):
                continue
            tasks[phase.id], action = self._dispatch(state, command, phase, task, tasks)
            actions.append(action)
        overall = ExecutionState.RUNNING if state.state is ExecutionState.RUNNING or any(
            task.state in (TaskState.RUNNING, TaskState.COMPLETED, TaskState.RETRY_WAIT, TaskState.TIMING_OUT) for task in tasks.values()
        ) else ExecutionState.QUEUED
        if failing:
            overall = ExecutionState.FAILED
            if state.state is not ExecutionState.FAILED:
                actions.append(Finish(_identifier("finish", state.request_id, command.command_id), overall, error=failed.error))
        elif state.cancellation_requested:
            # Cancellation wins only after every accepted attempt is quiescent.
            # Natural completion/failure may settle an attempt while Stop is in flight.
            settled = (TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED)
            if all(task.state in settled for task in tasks.values()):
                overall = ExecutionState.CANCELLED
                actions.append(Finish(_identifier("finish", state.request_id, command.command_id), overall))
        elif all(task.state is TaskState.COMPLETED for task in tasks.values()):
            overall = ExecutionState.COMPLETED
            actions.append(Finish(
                _identifier("finish", state.request_id, command.command_id), overall,
                tuple(tasks[phase_id].result for phase_id in state.workflow.outputs),
            ))
        replacement = replace(
            state, tasks=tuple(tasks[task.phase_id] for task in state.tasks), state=overall,
            revision=state.revision + 1, seen_commands=(*state.seen_commands, command.command_id),
            seen_messages=(*state.seen_messages, message_id) if message_id is not None else state.seen_messages,
        )
        return Decision(command.command_id, state.revision, replacement, tuple(actions))
