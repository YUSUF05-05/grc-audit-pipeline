"""Injected action effects; implementations own delivery evidence and quiescence."""

from typing import Protocol, runtime_checkable

from arch.models.dispatcher.evidence import Evidence
from arch.models.orchestrator.state import State
from arch.models.storage.record import Record


@runtime_checkable
class EffectInterface(Protocol):
    """Perform only the explicit action already chosen by the orchestration core.

    Durable effect identity is (record.request_id, record.action.action_id), not
    lease generation. Evidence must identify that action and the current claim
    generation. Implementations must validate ownership/context and prevent an
    older publisher from acting when claiming an effect was absent. Storage lease
    fencing alone cannot fence queues, external projections or processor threads.

    Dispatch uses the control worker's send; Transfer uses transfer, retaining its
    actual new receipt/message ID. Destinations, data and rule snapshots come from
    the action and must not be rerouted, relabeled or recalculated. Any unit rules
    context must be bound to its delivery before computation becomes eligible.
    Startup is delegated to the future supervisor; never duplicate an awake unit.

    Stop targets one request_message_id and confirms actual quiescence, including
    any synchronous thread. Requesting cancellation is not stopped evidence, and
    the whole worker/backlog must not be terminated. Finish projects the declared
    terminal outcome/outputs; it does not run a colleague's PDF/Excel algorithm.

    Evidence combinations (validated by implementations, not the field-only DTO):
    - dispatched: Dispatch/Transfer only, actual Receipt, no error.
    - stopped: Stop only, no receipt/error; the identified attempt has ended.
    - projected: Finish only, no receipt/error; projection is confirmed.
    - failed: CoreError and no receipt. Dispatch/Transfer failure must prove no
      publication and fenced=True before computation failure/retry is reported.
      Stop failure does not assert quiescence. Finish failure is not a phase
      Outcome: only proven-absent/fenced projection may be released for retry.
    - absent: no receipt/error, fenced=True; no effect happened and earlier
      publishers are fenced. Absence of a Stop effect is not a stopped processor.
    - uncertain: no confirmed receipt; optional error. Never infer failure,
      absence, projection or quiescence from a timeout, exception or empty queue.

    Existing GenericWorker does not supply durable publication identity/evidence
    or per-delivery rules registration. Concrete providers must add those required
    guarantees or return uncertain; this interface does not manufacture them.
    """

    async def execute(self, record: Record, state: State) -> Evidence:
        """Attempt a current execute-mode claim after latest-state preflight.

        Return confirmation only when the effect is known. Unexpected exceptions
        or cancellation may follow an effect; they are uncertain until reconciled,
        never automatic evidence that a send failed before publication.
        """
        ...

    async def reconcile(self, record: Record, state: State) -> Evidence:
        """Inspect/fence an uncertain effect; do not send/transfer/project it again.

        Required for every expired/reclaimed claim, including repeated recovery
        claims. A still-owned execute-mode claim may also reconcile after a lost
        response. Recover the original receipt/identity, confirmed stop/projection
        or authoritative fenced absence; otherwise return uncertain. An absent
        result authorizes release/withdrawal, not execution under a recovery lease.
        """
        ...
