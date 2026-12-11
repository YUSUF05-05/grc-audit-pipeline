"""Pure action-context/evidence checks and stable feedback construction."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import timezone

from arch.backend.orchestrator import validation
from arch.models.api.state import ExecutionState
from arch.models.dispatcher.evidence import Evidence
from arch.models.orchestrator.dispatch import Dispatch
from arch.models.orchestrator.finish import Finish
from arch.models.orchestrator.outcome import Outcome
from arch.models.orchestrator.progress import TaskState
from arch.models.orchestrator.stop import Stop
from arch.models.orchestrator.transfer import Transfer
from arch.models.storage.completion import Completion
from arch.models.storage.lease import Lease
from arch.models.storage.record import Record


def record(value: Record, owner_id: str) -> None:
    if not isinstance(value, Record) or not isinstance(value.action, (Dispatch, Transfer, Stop, Finish)) or not isinstance(value.lease, Lease):
        raise ValueError("Dispatcher requires a claimed action record with a lease.")
    lease = value.lease
    for item in (value.request_id, value.action.action_id, lease.owner_id, lease.token):
        validation.text(item, "claim identity")
    if (lease.request_id, lease.action_id, lease.owner_id, lease.generation) != (
        value.request_id, value.action.action_id, owner_id, value.claim_number,
    ) or type(lease.generation) is not int or lease.generation < 1 or lease.mode not in ("execute", "reconcile"):
        raise ValueError("Claim identities/generation/mode do not match this executor.")
    validation.clock(lease.acquired_at)
    validation.clock(lease.expires_at)
    if lease.acquired_at >= lease.expires_at:
        raise ValueError("Invalid claim lifetime.")


def same_claim(first, second) -> bool:
    """Expiry may grow on renewal; no other ownership identity may change."""
    return (first.request_id, first.action_id, first.owner_id, first.generation, first.token,
            first.mode, first.acquired_at) == (
        second.request_id, second.action_id, second.owner_id, second.generation, second.token,
        second.mode, second.acquired_at,
    ) and second.expires_at >= first.expires_at


def shutdown(state) -> bool:
    return state.cancellation_requested or state.state is ExecutionState.FAILED


def executable(item, state) -> bool:
    action = item.action
    if state.request_id != item.request_id:
        raise ValueError("Execution snapshot belongs to another request.")
    if isinstance(action, Finish):
        return state.state is action.state and state.state in (
            ExecutionState.COMPLETED, ExecutionState.FAILED, ExecutionState.CANCELLED,
        )
    task = next((task for task in state.tasks if task.phase_id == action.phase_id), None)
    if task is None:
        return False
    if isinstance(action, Stop):
        return (task.state in (TaskState.CANCELLING, TaskState.TIMING_OUT)
                and task.stop_action_id == action.action_id and task.dispatch_receipt is not None
                and task.dispatch_receipt.message_id == action.request_message_id)
    return (not shutdown(state) and state.state not in (ExecutionState.COMPLETED, ExecutionState.CANCELLED)
            and task.state is TaskState.DISPATCHING and task.dispatch_action_id == action.action_id)


def evidence(value, item, state):
    if not isinstance(value, Evidence) or type(value.generation) is not int or type(value.fenced) is not bool:
        raise ValueError("Effect provider must return typed Evidence.")
    if (value.request_id, value.action_id, value.generation) != (item.request_id, item.action.action_id, item.lease.generation):
        raise ValueError("Evidence identifies a different action/claim generation.")
    if value.error is not None:
        validation.error(value.error)
    action = item.action
    if value.kind == "dispatched" and isinstance(action, (Dispatch, Transfer)):
        validation.receipt(value.receipt)
        receipt = value.receipt
        if value.error is not None or (receipt.correlation_id, receipt.sender_id, receipt.target_id, receipt.data_id) != (
            state.correlation_id, action.request.sender_id, action.target_worker_id, action.data.meta.id,
        ):
            raise ValueError("Delivery evidence does not match the committed action.")
        if isinstance(action, Dispatch) and receipt.message_id != action.request.message_id:
            raise ValueError("Dispatch receipt changed its message ID.")
        if isinstance(action, Transfer) and receipt.message_id == action.request.message_id:
            raise ValueError("Transfer receipt must identify its new delivery.")
    elif value.kind in ("stopped", "projected"):
        if (value.kind == "stopped" and not isinstance(action, Stop)) or (value.kind == "projected" and not isinstance(action, Finish)):
            raise ValueError("Effect confirmation has the wrong action type.")
        if value.receipt is not None or value.error is not None:
            raise ValueError("Stop/projection confirmation cannot contain a receipt/error.")
    elif value.kind == "failed":
        if value.error is None or value.receipt is not None:
            raise ValueError("Definitive failure requires CoreError without a receipt.")
        if isinstance(action, (Dispatch, Transfer, Finish)) and not value.fenced:
            raise ValueError("Publication/projection failure must prove fenced absence.")
    elif value.kind == "absent":
        if not value.fenced or value.receipt is not None or value.error is not None:
            raise ValueError("Absence requires fencing and no receipt/error.")
    elif value.kind == "uncertain":
        if value.receipt is not None:
            raise ValueError("Uncertain evidence cannot contain a confirmed receipt.")
    else:
        raise ValueError("Evidence kind does not match its action.")


def completion(item, proof, state):
    if isinstance(item.action, Finish):
        return Completion(item.lease)
    status = {"dispatched": "dispatched", "stopped": "cancelled", "absent": "cancelled", "failed": "failed"}[proof.kind]
    receipt = asdict(proof.receipt) if proof.receipt is not None else None
    if receipt is not None:
        receipt["occurred_at"] = proof.receipt.occurred_at.astimezone(timezone.utc).isoformat()
    identity = (item.request_id, item.action.action_id, status, receipt,
                asdict(proof.error) if proof.error is not None else None)
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=True,
                                      separators=(",", ":")).encode()).hexdigest()
    outcome = Outcome(f"effect-{digest}", item.request_id, state.correlation_id, item.action.action_id,
                      item.action.phase_id, status, proof.receipt, proof.error)
    return Completion(item.lease, outcome)
