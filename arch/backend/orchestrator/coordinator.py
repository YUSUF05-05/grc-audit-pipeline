"""Async coordination of injected core/storage ports; no worker or queue effects."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from inspect import iscoroutinefunction
from uuid import uuid4

from arch.backend.orchestrator import validation
from arch.interfaces.core import Command, CoreInterface
from arch.interfaces.storage import StorageInterface
from arch.models.orchestrator.cancel import Cancel
from arch.models.orchestrator.decision import Decision
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.observe import Observe
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.retry import Retry
from arch.models.orchestrator.start import Start
from arch.models.orchestrator.state import State
from arch.models.orchestrator.tick import Tick
from arch.models.runtime.error import CoordinationError
from arch.models.runtime.result import Coordination
from arch.models.storage.commit import Commit
from arch.models.storage.completion import Completion
from arch.models.storage.conflict import Conflict
from arch.models.storage.error import StorageError
from arch.models.storage.lease import Lease
from arch.models.storage.record import Record
from arch.models.storage.status import ActionState
from arch.models.storage.transaction import Transaction


_REJECTIONS = {"transaction.invalid", "transaction.reused", "action.conflict", "lease.lost"}


class Coordinator:
    """Load/decide/commit with fresh clocks and bounded conflict retries.

    clock is a synchronous injected provider, not a timer. No mutable current
    request is stored on this object, so concurrent calls use storage's CAS.
    Only known revision conflicts are automatically retried. An uncertain write
    is returned intact for resume(), never replaced with a freshly decided body.
    """

    def __init__(self, core: CoreInterface, storage: StorageInterface, *, clock: Callable[[], datetime], conflict_limit: int = 3):
        if not isinstance(core, CoreInterface) or not callable(getattr(core, "decide", None)):
            raise TypeError("Coordinator requires a CoreInterface implementation.")
        if not isinstance(storage, StorageInterface):
            raise TypeError("Coordinator requires a StorageInterface implementation.")
        if not callable(clock) or iscoroutinefunction(clock) or iscoroutinefunction(getattr(clock, "__call__", None)):
            raise TypeError("Coordinator requires a synchronous clock provider.")
        if type(conflict_limit) is not int or conflict_limit < 1:
            raise ValueError("conflict_limit must be a positive integer.")
        self.core, self.storage, self.clock = core, storage, clock
        self.conflict_limit = conflict_limit

    @staticmethod
    def _reject(request_id, code, message, *, retryable=False, **context):
        return Coordination("rejected", request_id, error=CoordinationError(code, message, retryable), **context)

    def _time(self):
        value = self.clock()
        validation.clock(value)
        return value

    async def handle(self, command: Command) -> Coordination:
        if not isinstance(command, (Start, Observe, Cancel, Retry, Tick)):
            return self._reject(None, "command.invalid", "Use handle for commands and complete for action Outcomes.")
        try:
            for field in ("command_id", "request_id", "correlation_id"):
                validation.text(getattr(command, field), field)
        except (TypeError, ValueError) as exc:
            return self._reject(None, "command.invalid", str(exc))
        return await self._apply(command.request_id, command)

    async def complete(self, completion: Completion) -> Coordination:
        try:
            if not isinstance(completion, Completion) or not isinstance(completion.lease, Lease):
                raise ValueError("complete requires a Completion with a Lease.")
            ownership = completion.lease
            for field in ("request_id", "action_id", "owner_id", "token"):
                validation.text(getattr(ownership, field), field)
            if type(ownership.generation) is not int or ownership.generation < 1 or ownership.mode not in ("execute", "reconcile"):
                raise ValueError("Invalid lease generation or mode.")
            validation.clock(ownership.acquired_at)
            validation.clock(ownership.expires_at)
            if ownership.acquired_at >= ownership.expires_at:
                raise ValueError("Lease expiration must follow acquisition.")
            outcome = completion.outcome
            if outcome is not None:
                if not isinstance(outcome, Outcome):
                    raise ValueError("Phase completion requires an Outcome.")
                for field in ("command_id", "request_id", "correlation_id", "action_id", "phase_id"):
                    validation.text(getattr(outcome, field), field)
                if (outcome.request_id, outcome.action_id) != (ownership.request_id, ownership.action_id):
                    raise ValueError("Completion and lease identities differ.")
        except (TypeError, ValueError) as exc:
            return self._reject(None, "completion.invalid", str(exc))
        return await self._apply(ownership.request_id, outcome, completion)

    async def resume(self, transaction: Transaction) -> Coordination:
        try:
            if not isinstance(transaction, Transaction):
                raise ValueError("resume requires the exact pending Transaction.")
            validation.text(transaction.id, "transaction_id")
            validation.text(transaction.request_id, "request_id")
        except (TypeError, ValueError) as exc:
            return self._reject(None, "transaction.invalid", str(exc))
        # Do not precheck current ownership/state: journal replay must come first.
        return await self._write(transaction)

    async def _completion_record(self, completion):
        ownership = completion.lease
        record = await self.storage.action(ownership.request_id, ownership.action_id)
        if isinstance(record, StorageError):
            return Coordination("rejected", ownership.request_id, error=record)
        if record is None:
            return self._reject(ownership.request_id, "action.missing", "Completion identifies no stored action.")
        if not isinstance(record, Record) or (record.request_id, record.action.action_id) != (ownership.request_id, ownership.action_id):
            return self._reject(ownership.request_id, "storage.invalid", "Storage returned a different action record.")
        outcome = completion.outcome
        if isinstance(record.action, Finish):
            if outcome is not None:
                return self._reject(ownership.request_id, "completion.invalid", "Finish completion has no Outcome.")
        elif outcome is None or record.action.phase_id != outcome.phase_id:
            return self._reject(ownership.request_id, "completion.invalid", "Outcome does not identify the stored phase.")
        if record.state is ActionState.COMPLETED:
            if record.claim_number != ownership.generation:
                return Coordination("rejected", ownership.request_id, error=StorageError("lease.lost", "Completion has an older claim generation."))
            if record.outcome != outcome:
                return self._reject(ownership.request_id, "completion.conflict", "Stored completion evidence differs.")
            return Coordination("unchanged", ownership.request_id)
        if record.state is not ActionState.CLAIMED or record.lease != ownership:
            return Coordination("rejected", ownership.request_id, error=StorageError("lease.lost", "Completion no longer owns this action."))
        try:
            now = self._time()
        except (TypeError, ValueError) as exc:
            return self._reject(ownership.request_id, "clock.invalid", str(exc))
        if not ownership.acquired_at <= now < ownership.expires_at:
            return Coordination("rejected", ownership.request_id, error=StorageError("lease.lost", "Completion lease is expired or not yet active."))
        return record

    async def _apply(self, request_id, command, completion=None):
        for conflicts in range(self.conflict_limit):
            if completion is not None:
                record = await self._completion_record(completion)
                if isinstance(record, Coordination):
                    return replace(record, conflicts=conflicts)
                if command is None:  # Confirmed Finish projection, no core input.
                    return await self._write(Transaction(uuid4().hex, request_id, completion=completion), conflicts=conflicts)
            current = await self.storage.load(request_id)
            if isinstance(current, StorageError):
                return Coordination("rejected", request_id, error=current, conflicts=conflicts)
            if current is not None and not isinstance(current, State):
                return self._reject(request_id, "storage.invalid", "Storage returned an invalid execution snapshot.", conflicts=conflicts)
            try:
                now = self._time()
            except (TypeError, ValueError) as exc:
                return self._reject(request_id, "clock.invalid", str(exc), conflicts=conflicts)
            decision = self.core.decide(current, command, now=now)
            if not isinstance(decision, Decision) or decision.command_id != command.command_id:
                return self._reject(request_id, "core.invalid", "Core returned an invalid decision identity.", conflicts=conflicts)
            if decision.error is not None:
                return Coordination("rejected", request_id, decision=decision, error=decision.error, conflicts=conflicts)
            if decision.state is None or decision.state.request_id != request_id:
                return self._reject(request_id, "core.invalid", "Core returned no matching execution state.", decision=decision, conflicts=conflicts)
            if completion is None and decision.state == current and not decision.actions:
                return Coordination("unchanged", request_id, decision=decision, conflicts=conflicts)
            result = await self._write(Transaction(uuid4().hex, request_id, decision, completion), conflicts=conflicts)
            if result.conflict is None:
                return result
            if conflicts + 1 == self.conflict_limit:
                return replace(result, error=CoordinationError("revision.contended", "Revision conflict limit reached; resubmit the original input.", True), conflicts=conflicts + 1)
        raise AssertionError("Unreachable conflict loop.")

    async def _write(self, transaction, *, conflicts=0):
        try:
            now = self._time()
        except (TypeError, ValueError) as exc:
            return self._reject(transaction.request_id, "clock.invalid", str(exc), decision=transaction.decision, conflicts=conflicts)
        try:
            receipt = await self.storage.commit(transaction, now=now)
        except Exception as exc:
            return Coordination("pending", transaction.request_id, decision=transaction.decision, transaction=transaction,
                                error=CoordinationError("storage.uncertain", f"Commit raised {type(exc).__name__}; resolve the exact transaction.", True), conflicts=conflicts)
        action_ids = tuple(action.action_id for action in transaction.decision.actions) if transaction.decision is not None else ()
        completed_id = transaction.completion.lease.action_id if transaction.completion is not None else None
        if (isinstance(receipt, Commit) and (receipt.transaction_id, receipt.request_id, receipt.action_ids, receipt.completed_action_id) == (
            transaction.id, transaction.request_id, action_ids, completed_id,
        ) and (transaction.decision is None or receipt.revision == transaction.decision.state.revision)):
            return Coordination("committed", transaction.request_id, decision=transaction.decision, receipt=receipt, conflicts=conflicts)
        if isinstance(receipt, Conflict):
            return Coordination("rejected", transaction.request_id, decision=transaction.decision, conflict=receipt,
                                error=CoordinationError("revision.conflict", "Execution revision changed; resubmit the original input.", True), conflicts=conflicts + 1)
        if isinstance(receipt, StorageError):
            pending = receipt.code not in _REJECTIONS
            return Coordination("pending" if pending else "rejected", transaction.request_id, decision=transaction.decision,
                                transaction=transaction if pending else None, error=receipt, conflicts=conflicts)
        return Coordination("pending", transaction.request_id, decision=transaction.decision, transaction=transaction,
                            error=CoordinationError("storage.uncertain", "Storage returned no matching commit receipt; resolve the exact transaction.", True), conflicts=conflicts)
