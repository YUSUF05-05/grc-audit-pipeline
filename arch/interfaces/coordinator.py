"""Runtime application port joining a pure core to atomic persistence."""

from typing import Protocol, runtime_checkable

from arch.interfaces.core import Command
from arch.models.runtime.result import Coordination
from arch.models.storage.completion import Completion
from arch.models.storage.transaction import Transaction


@runtime_checkable
class CoordinatorInterface(Protocol):
    """Apply commands or confirmed action feedback; no effects execute here.

    Implementations use injected core/storage ports and an aware clock provider.
    A committed result confirms a storage receipt; unchanged means existing state
    or matching completion evidence already satisfies the call. Rejected results
    contain a core/storage/coordination error and grant no execution permission.
    Pending results retain an exact uncertain transaction for resume(). Never
    execute proposed actions from a pending/rejected decision: executors claim
    committed outbox records through storage separately.
    """

    async def handle(self, command: Command) -> Coordination:
        """Load, decide and commit; reload/redecide on bounded revision conflicts.

        Action Outcomes enter through complete() so their acknowledgement is
        atomic with the next state/actions. Ordinary unchanged decisions need no
        write. A distinct transaction ID is used after a known revision conflict.
        """
        ...

    async def complete(self, completion: Completion) -> Coordination:
        """Apply a confirmed effect and atomically acknowledge its claimed record.

        Phase feedback must match the action/current lease; Finish has no Outcome.
        Completion evidence and generation matching an already-completed record
        returns unchanged without another write. Mismatched evidence is rejected.
        Retryable storage/load errors do not cause any external effect execution.
        """
        ...

    async def resume(self, transaction: Transaction) -> Coordination:
        """Retry the identical uncertain write with fresh commit time, not a new body.

        Original transaction IDs, decisions and lease snapshots must be preserved.
        Replay lookup can confirm earlier success after state/ownership advances.
        A known Conflict is returned for explicit resubmission of the original
        command/completion; resume does not reconstruct commands or execute work.
        Cancellation/unexpected core/load failures may propagate. Keep original
        command/completion identities for restart recovery and never infer that
        cancelling a waiter stopped an in-flight storage transaction.
        """
        ...
