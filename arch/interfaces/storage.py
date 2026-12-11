"""Async persistence port for atomic workflow decisions and a durable action log.

These are adapter obligations, not a database implementation. Models contain
fields only. Runtime supplies aware clocks and executes effects after commit.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from arch.models.orchestrator.state import State
from arch.models.storage.commit import Commit
from arch.models.storage.conflict import Conflict
from arch.models.storage.error import StorageError
from arch.models.storage.lease import Lease
from arch.models.storage.record import Record
from arch.models.storage.transaction import Transaction


@runtime_checkable
class StorageInterface(Protocol):
    """One consistency boundary for execution snapshots and their action outbox.

    A write must survive a successful commit and be visible atomically: state,
    new actions, completion evidence and the transaction receipt are all saved,
    or none are. Splitting these across independent stores is insufficient.
    The key for an action is (request_id, action_id); transaction IDs are also
    request-scoped. References stay opaque; this port does not store/open/delete
    the referenced files or manage the communication worker's queue entries.

    All IDs must be nonempty valid Unicode, clocks aware and durations finite,
    positive and representable. Validation belongs to the adapter. Serialization
    must round-trip concrete model types, enums, tuples, bytes and aware times
    without modifying the workflow/rules snapshot or decoding domain content.
    Protocol runtime checks verify member presence only, not these guarantees.
    """

    async def load(self, requestId: str) -> State | StorageError | None:
        """Read an independent snapshot, or None when this execution is absent."""
        ...

    async def action(self, requestId: str, actionId: str) -> Record | StorageError | None:
        """Read current ownership and durable effect evidence, without consuming it.

        Completed records remain queryable. COMPLETED means the action's feedback
        was applied (or a Finish effect confirmed), not computation success.
        PENDING has no lease/evidence; CLAIMED has a matching lease/generation;
        COMPLETED has no lease, has completed_at, and preserves phase feedback.
        """
        ...

    async def commit(self, transaction: Transaction, *, now: datetime) -> Commit | Conflict | StorageError:
        """Atomically persist a decision, new actions and optional effect completion.

        Replay lookup comes first: the same request/transaction ID with identical
        Transaction content returns its original Commit, even after state/leases
        advanced. now is not part of replay identity. Reusing the ID with different
        content returns transaction.reused, with no changes. A fresh transaction
        must contain a decision, a completion, or both; failed attempts/conflicts
        must not reserve its ID. Query action/load or retry the identical write
        after an uncertain commit response; never re-execute an effect to check.

        Decision rules:
        - Reject decision.error, absent replacement state and invalid identities.
        - expected_revision=None requires absent state and replacement revision 1.
        - Otherwise compare the stored revision exactly; mismatch returns Conflict
          with actual_revision (None means missing). Do not save any part of it.
        - A changed state must advance by exactly one revision and retain the
          request/correlation, workflow and input identity. An equal-state no-op
          may use the current revision, with no new actions; it can acknowledge
          stale feedback without fabricating a state change.
        - Insert every new action with the replacement revision, its original
          zero-based position and created_at=now. IDs must be unique within the
          write and unused for this request; conflicts never overwrite records.

        Completion rules:
        - Require the exact current, unexpired lease, including owner, token,
          generation and mode. Expired/replaced ownership returns lease.lost.
        - Dispatch/Transfer/Stop completion requires its confirmed Outcome and the
          Decision obtained by applying that Outcome to the current core state.
          Decision.command_id must equal Outcome.command_id. Request, correlation,
          phase and action IDs must agree with the recorded action. Dispatch /
          Transfer allow dispatched, failed or confirmed-unpublished cancelled;
          Stop allows cancelled or failed. Receipt/error combinations follow the
          core contract; a transfer's actual returned receipt must be preserved.
        - A core no-op may acknowledge a stale/duplicate Outcome after the revision
          check. A rejected core decision must not silently consume the action.
        - Finish completion has no Outcome and no Decision: its projection/effect
          has been confirmed independently, and the execution state is unchanged.
        - Mark the old record COMPLETED, clear its lease and save completed_at=now
          plus the immutable Outcome, together with the decision/new actions.

        Return the committed revision, newly inserted action IDs in decision order
        and optional completed action ID. lease.lost, transaction.invalid,
        transaction.reused and action.conflict are expected StorageError codes.
        Unexpected I/O/cancellation may propagate; interrupted responses may be
        ambiguous. This port alone does not guarantee exactly-once side effects.
        """
        ...

    async def claim(
        self, ownerId: str, *, now: datetime, lease_seconds: float, limit: int = 1,
    ) -> tuple[Record, ...] | StorageError:
        """Acquire action leases atomically; limit must be a positive integer.

        Eligible records are PENDING and expired CLAIMED records. Order by
        (created_at, request_id, revision, position, action_id), returning up to
        limit, or an empty tuple. Never grant an unexpired lease to another caller.
        Each grant increments claim_number/generation and creates a new opaque
        token, acquired_at=now, expires_at=now+lease_seconds. A pending action uses
        mode=execute; every expired claim uses mode=reconcile, including repeated
        recovery claims. No execution is implied by a claim.

        Reconciliation must determine whether the old effect happened. Expiration
        is not proof of no delivery: do not resend or regenerate a transfer ID.
        Known effect evidence can complete a reconciled claim through commit.
        If still uncertain, retain/reconcile ownership rather than release it as
        executable. Storage fencing protects writes, not external queues/threads;
        runtime must fence the previous publisher before declaring no effect.
        """
        ...

    async def renew(self, lease: Lease, *, now: datetime, lease_seconds: float) -> Lease | StorageError:
        """Extend exact current ownership before expiry, preserving mode/token/generation.

        Never shorten expires_at: use max(current expiry, now+lease_seconds).
        Return the Lease for later operations; a snapshot with the earlier expiry
        is stale after extension. A missing, expired or replaced lease returns lease.lost.
        """
        ...

    async def release(self, lease: Lease, *, now: datetime) -> Record | StorageError:
        """Return exact current, unexpired ownership to PENDING, clearing the lease.

        Caller must prove no effect occurred and fence any earlier publisher;
        an unattempted action qualifies, an uncertain send does not. Preserve
        action/order/claim_number and leave execution state unchanged. This is
        not completion, computation failure or cancellation feedback. Other
        ownership returns lease.lost. Completed actions cannot be released.
        Runtime must inspect latest workflow state before executing claimed work;
        a cancelled/failed workflow may require publication withdrawal instead.
        """
        ...
