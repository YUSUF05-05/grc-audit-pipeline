"""Lifecycle adapter around a unit's computation worker, not its algorithm."""

from typing import Protocol, runtime_checkable

from arch.models.message.delivery import Delivery
from arch.models.supervisor.attempt import Attempt
from arch.models.supervisor.binding import Binding
from arch.models.supervisor.registration import Registration


@runtime_checkable
class RunnerInterface(Protocol):
    """Own one registered unit's per-delivery processing and cancellation tracking.

    The supervisor receives a delivery once, resolves its exact Binding and then
    passes both here. Validate header identity, input schema/version and pinned
    rules schema/version before running the unit. Decode rules with unit-owned
    codec/types, not in the supervisor/data models. Reply through the registration's
    explicit reply_worker_id; do not choose a workflow destination or alter rules.

    ComputationWorker.run currently performs its own recv and takes typed rules
    up front. A concrete adapter must bridge the already-consumed Delivery exactly
    once (for example with an attempt-scoped communication facade), not recv a
    second message or put the consumed delivery back on the shared queue. It must
    retain input/process/output behavior and actual result/lifecycle publication.

    Cancellation tracks underlying work, not just its asyncio waiter. A cancelled
    waiter around a synchronous thread does not establish quiescence. Retain/join
    the real work and gate future result/lifecycle sends for the stopped delivery.
    Report cancelling/quiescent=False while work remains. Terminal quiescent=True
    requires no outstanding computation, callbacks or further sends for this
    message. Already-completed/failed work may retain its truthful terminal state.
    No algorithm, schema conversion or processor implementation is supplied here.
    """

    registration: Registration
    instance_id: str

    async def run(self, delivery: Delivery, binding: Binding) -> Attempt:
        """Process the supplied matching delivery; never consume another input.

        Establish attempt tracking before the first suspension, so concurrent
        cancellation cannot miss an accepted run. Existing hooks produce result/state data. This return
        describes attempt activity only; it does not complete a core phase or API
        execution. Failures/cancellation must retain inspectable work tracking.
        Async hooks must await/clean up their own work on cancellation; detached
        threads/tasks cannot be proven quiescent by an outer runner adapter.
        """
        ...

    async def cancel(self, messageId: str) -> Attempt:
        """Request cancellation of one delivery and report its actual activity.

        Do not cancel the whole worker or unrelated backlog. A request receipt or
        cancellation exception cannot be relabeled as quiescent confirmation.
        """
        ...

    async def inspect(self, messageId: str) -> Attempt | None:
        """Read non-consuming tracking; None means unknown, never proven stopped."""
        ...
