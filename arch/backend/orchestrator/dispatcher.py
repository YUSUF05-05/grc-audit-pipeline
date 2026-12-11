"""Leased outbox execution through injected effects and coordinator ports."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from inspect import iscoroutinefunction

from arch.backend.orchestrator import effects, validation
from arch.interfaces.coordinator import CoordinatorInterface
from arch.interfaces.effect import EffectInterface
from arch.interfaces.storage import StorageInterface
from arch.models.dispatcher.configuration import DispatcherConfig
from arch.models.dispatcher.error import DispatchError
from arch.models.dispatcher.evidence import Evidence
from arch.models.dispatcher.result import Execution
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.state import State
from arch.models.orchestrator.transfer import Transfer
from arch.models.runtime.result import Coordination
from arch.models.storage.commit import Commit
from arch.models.storage.completion import Completion
from arch.models.storage.record import Record
from arch.models.storage.status import ActionState
from arch.models.storage.error import StorageError


class Dispatcher:
    """One-step executor. Lease heartbeat runs only while its effect is in flight.

    There is no scheduling loop, worker instance, domain algorithm or shared
    current-action field. Providers own durable publication and actual stopping.
    """

    def __init__(self, configuration: DispatcherConfig, storage: StorageInterface,
                 coordinator: CoordinatorInterface, provider: EffectInterface, *, clock: Callable[[], datetime]):
        if not isinstance(configuration, DispatcherConfig):
            raise TypeError("Dispatcher requires DispatcherConfig.")
        validation.text(configuration.owner_id, "owner_id")
        seconds = configuration.lease_seconds
        try:
            valid = type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0 and timedelta(seconds=seconds) > timedelta(0)
        except OverflowError:
            valid = False
        if not valid:
            raise ValueError("Lease duration must be finite, positive and representable.")
        if not isinstance(storage, StorageInterface) or not isinstance(coordinator, CoordinatorInterface) or not isinstance(provider, EffectInterface):
            raise TypeError("Dispatcher requires storage, coordinator and effect ports.")
        if not callable(clock) or iscoroutinefunction(clock) or iscoroutinefunction(getattr(clock, "__call__", None)):
            raise TypeError("Dispatcher requires a synchronous aware clock.")
        self.configuration, self.storage, self.coordinator, self.provider = configuration, storage, coordinator, provider
        self.clock = clock

    def _time(self):
        value = self.clock()
        validation.clock(value)
        return value

    @staticmethod
    def _pending(record, error, **context):
        return Execution("pending", record, error=error, **context)

    @staticmethod
    def _error(code, message):
        return DispatchError(code, message, True)

    async def step(self) -> Execution:
        try:
            now = self._time()
        except (TypeError, ValueError) as exc:
            return Execution("rejected", error=DispatchError("clock.invalid", str(exc)))
        try:
            records = await self.storage.claim(self.configuration.owner_id, now=now,
                                               lease_seconds=self.configuration.lease_seconds, limit=1)
        except Exception as exc:
            return Execution("rejected", error=self._error("claim.uncertain", f"Claim raised {type(exc).__name__}; no effect was invoked."))
        if isinstance(records, StorageError):
            return Execution("rejected", error=records)
        if type(records) is not tuple or len(records) > 1:
            return Execution("rejected", error=DispatchError("claim.invalid", "Storage returned an invalid claim batch."))
        if not records:
            return Execution("idle")
        try:
            effects.record(records[0], self.configuration.owner_id)
        except (TypeError, ValueError) as exc:
            return Execution("rejected", error=DispatchError("claim.invalid", str(exc)))
        return await self._process(records[0])

    async def _current(self, reference):
        try:
            effects.record(reference, self.configuration.owner_id)
            current = await self.storage.action(reference.request_id, reference.action.action_id)
            if isinstance(current, StorageError):
                return current
            if not isinstance(current, Record) or (current.request_id, current.action, current.revision, current.position, current.created_at) != (
                reference.request_id, reference.action, reference.revision, reference.position, reference.created_at,
            ):
                return self._error("record.changed", "Stored action is missing or differs from the claimed record.")
            if current.claim_number != reference.claim_number:
                return StorageError("lease.lost", "A different claim generation owns this action.")
            if current.state in (ActionState.COMPLETED, ActionState.PENDING):
                return current
            if current.state is not ActionState.CLAIMED or current.lease is None or not effects.same_claim(reference.lease, current.lease):
                return StorageError("lease.lost", "Action ownership was replaced.")
            now = self._time()
            if not current.lease.acquired_at <= now < current.lease.expires_at:
                return StorageError("lease.lost", "Action lease is expired or not yet active.")
            return current
        except (TypeError, ValueError) as exc:
            return self._error("claim.invalid", str(exc))
        except Exception as exc:
            return self._error("storage.uncertain", f"Reading ownership raised {type(exc).__name__}.")

    async def _state(self, record):
        try:
            state = await self.storage.load(record.request_id)
            if isinstance(state, StorageError):
                return state
            if not isinstance(state, State) or state.request_id != record.request_id:
                return self._error("state.missing", "No matching execution snapshot is available.")
            return state
        except Exception as exc:
            return self._error("storage.uncertain", f"Loading execution raised {type(exc).__name__}.")

    async def _renew(self, record):
        try:
            lease = await self.storage.renew(record.lease, now=self._time(), lease_seconds=self.configuration.lease_seconds)
            if isinstance(lease, StorageError):
                return lease
            if not effects.same_claim(record.lease, lease):
                return self._error("lease.invalid", "Renewal changed the claim identity.")
            return replace(record, lease=lease)
        except Exception as exc:
            return self._error("lease.uncertain", f"Lease renewal raised {type(exc).__name__}.")

    async def _perform(self, record, state, reconcile):
        held = {"record": record, "error": None}

        async def invoke():
            method = self.provider.reconcile if reconcile else self.provider.execute
            return await method(record, state)

        async def heartbeat():
            while True:
                await asyncio.sleep(self.configuration.lease_seconds / 3)
                renewed = await self._renew(held["record"])
                if not isinstance(renewed, Record):
                    held["error"] = renewed
                    return
                held["record"] = renewed

        work, pulse = asyncio.create_task(invoke()), asyncio.create_task(heartbeat())
        try:
            done, _ = await asyncio.wait((work, pulse), return_when=asyncio.FIRST_COMPLETED)
            if work not in done:
                work.cancel()
            result, = await asyncio.gather(work, return_exceptions=True)
            if isinstance(result, BaseException):
                result = held["error"] or self._error("effect.uncertain", f"Effect did not confirm its outcome ({type(result).__name__}).")
            return held["record"], result
        finally:
            work.cancel()
            pulse.cancel()
            await asyncio.gather(work, pulse, return_exceptions=True)

    def _already(self, reference, stored):
        return Execution("completed", reference, completion=Completion(reference.lease, stored.outcome),
                         coordination=Coordination("unchanged", reference.request_id))

    async def _process(self, reference, *, reconcile=False):
        current = await self._current(reference)
        if not isinstance(current, Record):
            return self._pending(reference, current)
        if current.state is ActionState.COMPLETED:
            return self._already(reference, current)
        if current.state is not ActionState.CLAIMED:
            return self._pending(reference, StorageError("lease.lost", "Action is not currently claimed."))
        state = await self._state(current)
        if not isinstance(state, State):
            return self._pending(current, state)
        current = await self._renew(current)
        if not isinstance(current, Record):
            return self._pending(reference, current)
        mode = reconcile or current.lease.mode == "reconcile" or not effects.executable(current, state)
        held, proof = await self._perform(current, state, mode)
        if not isinstance(proof, Evidence):
            error = proof if isinstance(proof, (DispatchError, StorageError)) else self._error("evidence.invalid", "Effect returned no Evidence.")
            return self._pending(held, error)
        return await self._accept(held, proof)

    async def _accept(self, record, proof):
        state = await self._state(record)
        if not isinstance(state, State):
            return self._pending(record, state, evidence=proof)
        try:
            effects.evidence(proof, record, state)
        except (TypeError, ValueError) as exc:
            return self._pending(record, DispatchError("evidence.invalid", str(exc)), evidence=proof)
        if proof.kind == "uncertain":
            return self._pending(record, proof.error or self._error("effect.uncertain", "Provider could not confirm the effect."), evidence=proof)
        if proof.kind == "absent" or (proof.kind == "failed" and isinstance(record.action, Finish)):
            if proof.kind == "absent" and isinstance(record.action, (Dispatch, Transfer)) and effects.shutdown(state):
                completion = effects.completion(record, proof, state)
                return await self._ack(Execution("pending", record, proof, completion))
            if not effects.executable(record, state):
                return self._pending(record, self._error("action.obsolete", "Absent effect has no executable current context; reconciliation is required."), evidence=proof)
            return await self._release(record, proof)
        completion = effects.completion(record, proof, state)
        return await self._ack(Execution("pending", record, proof, completion))

    async def _release(self, reference, proof):
        current = await self._current(reference)
        if not isinstance(current, Record):
            return self._pending(reference, current, evidence=proof)
        if current.state is ActionState.COMPLETED:
            return self._already(reference, current)
        if current.state is ActionState.PENDING:
            return Execution("released", current, proof, error=proof.error)
        try:
            released = await self.storage.release(current.lease, now=self._time())
        except Exception as exc:
            return self._pending(current, self._error("release.uncertain", f"Release raised {type(exc).__name__}."), evidence=proof)
        if (isinstance(released, Record) and released.state is ActionState.PENDING and released.lease is None
                and (released.request_id, released.action, released.claim_number) == (current.request_id, current.action, current.claim_number)):
            return Execution("released", released, proof, error=proof.error)
        return self._pending(current, released if isinstance(released, StorageError) else self._error("release.uncertain", "Storage did not confirm release."), evidence=proof)

    async def _ack(self, execution):
        current = await self._current(execution.record)
        if not isinstance(current, Record):
            return replace(execution, error=current)
        if current.state is ActionState.CLAIMED:
            renewed = await self._renew(current)
            if not isinstance(renewed, Record):
                return replace(execution, error=renewed)
            execution = replace(execution, record=renewed, completion=replace(execution.completion, lease=renewed.lease))
        elif current.state is not ActionState.COMPLETED:
            return replace(execution, error=StorageError("lease.lost", "Action is no longer claimed."))
        try:
            result = await self.coordinator.complete(execution.completion)
        except Exception as exc:
            return replace(execution, error=self._error("ack.uncertain", f"Acknowledgement raised {type(exc).__name__}."))
        return await self._coordinated(execution, result)

    async def _coordinated(self, execution, result):
        if not isinstance(result, Coordination) or result.request_id != execution.record.request_id:
            return replace(execution, error=self._error("ack.uncertain", "Coordinator returned no matching confirmation."))
        updated = replace(execution, coordination=result, error=result.error or (execution.evidence.error if execution.evidence else None))
        if result.status == "committed" and isinstance(result.receipt, Commit) and (
            result.receipt.request_id, result.receipt.completed_action_id
        ) == (execution.record.request_id, execution.record.action.action_id):
            return replace(updated, status="completed")
        if result.status == "unchanged":
            current = await self._current(execution.record)
            if isinstance(current, Record) and current.state is ActionState.COMPLETED and current.outcome == execution.completion.outcome:
                return replace(updated, status="completed")
        return replace(updated, status="pending", error=updated.error or self._error("ack.pending", "Action completion has not been confirmed."))

    async def recover(self, execution: Execution) -> Execution:
        if not isinstance(execution, Execution) or execution.status != "pending" or not isinstance(execution.record, Record) or execution.record.lease is None:
            return Execution("rejected", error=DispatchError("execution.invalid", "Recover requires a retained pending execution with its claim."))
        try:
            effects.record(execution.record, execution.record.lease.owner_id)
            if execution.completion is not None:
                if not isinstance(execution.evidence, Evidence) or execution.completion.lease != execution.record.lease:
                    raise ValueError("Retained completion must preserve its claim and effect evidence.")
                if (execution.evidence.request_id, execution.evidence.action_id, execution.evidence.generation) != (
                    execution.record.request_id, execution.record.action.action_id, execution.record.claim_number,
                ):
                    raise ValueError("Retained evidence belongs to another action or generation.")
        except (TypeError, ValueError) as exc:
            return replace(execution, error=DispatchError("execution.invalid", str(exc)))
        coordination = execution.coordination
        if coordination is not None and coordination.status == "pending" and coordination.transaction is not None:
            transaction = coordination.transaction
            if transaction.request_id != execution.record.request_id or transaction.completion != execution.completion or execution.completion is None:
                return replace(execution, error=DispatchError("execution.invalid", "Pending transaction does not match its completion."))
            try:
                resumed = await self.coordinator.resume(transaction)
            except Exception as exc:
                return replace(execution, error=self._error("ack.uncertain", f"Resume raised {type(exc).__name__}."))
            result = await self._coordinated(execution, resumed)
            if result.status == "completed" or not isinstance(resumed, Coordination) or resumed.conflict is None:
                return result
            execution = replace(execution, coordination=None, error=None)
        if execution.completion is not None:
            state = await self._state(execution.record)
            if not isinstance(state, State):
                return replace(execution, error=state)
            try:
                effects.evidence(execution.evidence, execution.record, state)
                expected = effects.completion(execution.record, execution.evidence, state)
                if expected != execution.completion:
                    raise ValueError("Retained confirmation differs from its immutable evidence.")
            except (TypeError, ValueError, KeyError) as exc:
                return replace(execution, error=DispatchError("execution.invalid", str(exc)))
            return await self._ack(execution)
        current = await self._current(execution.record)
        if isinstance(current, Record) and current.state is ActionState.PENDING and execution.evidence is not None:
            state = await self._state(execution.record)
            if isinstance(state, State):
                try:
                    effects.evidence(execution.evidence, execution.record, state)
                    if execution.evidence.kind == "absent" or (execution.evidence.kind == "failed" and isinstance(execution.record.action, Finish)):
                        return Execution("released", current, execution.evidence, error=execution.evidence.error)
                except (TypeError, ValueError):
                    pass
        if execution.evidence is not None and execution.evidence.kind != "uncertain":
            state = await self._state(execution.record)
            if isinstance(state, State):
                try:
                    effects.evidence(execution.evidence, execution.record, state)
                except (TypeError, ValueError):
                    pass
                else:
                    return await self._accept(execution.record, execution.evidence)
        return await self._process(execution.record, reconcile=True)
