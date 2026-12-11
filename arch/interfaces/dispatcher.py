"""One-step outbox execution port; scheduling and supervisor loops are separate."""

from typing import Protocol, runtime_checkable

from arch.models.dispatcher.result import Execution


@runtime_checkable
class DispatcherInterface(Protocol):
    """Use injected storage, coordinator, effects, configuration and aware clock.

    No workflow routing or domain calculation occurs here. owner_id is a runtime
    executor identity, not a worker target. Configuration/lease durations and
    returned evidence require backend validation. Models contain fields only;
    runtime protocol checks establish member presence, not these guarantees.
    """

    async def step(self) -> Execution:
        """Claim and handle at most one committed action, returning idle if none.

        Validate a current owned lease and load latest execution state before
        performing an effect. Refresh/renew ownership for long operations. Read
        failures, stale leases and invalid evidence grant no execution permission.
        New execute-mode claims may call EffectInterface.execute; expired recovery
        claims call reconcile only. Never execute actions taken directly from an
        uncommitted core/coordination result.

        Recheck whether publication is still required. Shutdown may authorize
        withdrawal only when non-publication and publisher fencing are known.
        Conflicting/stale action context must be resolved from durable evidence,
        not silently dropped or interpreted as a fresh route. A cancellation
        racing after preflight can still yield delivery: report the actual receipt
        so the core can return Stop for that real message.

        Build one stable Outcome command from confirmed phase evidence, retaining
        the actual receipt. Its identity must not change with lease generations or
        acknowledgement retries. Pass Completion(current lease, Outcome) to coordinator
        complete; Finish uses Completion(lease) without Outcome. stopped maps to
        cancelled feedback for Stop, not a workflow cancellation decision. failed
        Stop feedback records a stop error without retrying live computation.

        Fenced absent Dispatch/Transfer during shutdown can acknowledge confirmed
        unpublished cancellation. Otherwise proven-unexecuted work is released
        for a later execute-mode claim. Failed Finish never invents a phase ID or
        completes projection; release requires authoritative absence and fencing.

        Return completed only after coordination committed or matching durable
        completion evidence is unchanged. This acknowledges the action, not unit
        processing completion. released requires successful storage.release;
        pending preserves evidence/completion/uncertain transaction for recovery.
        Effect uncertainty must not be reported as a definite failed Outcome.
        A failed/uncertain acknowledgement must never repeat the external effect.
        """
        ...

    async def recover(self, execution: Execution) -> Execution:
        """Resolve a retained pending result; do not repeat an effect to check it.

        For uncertain coordination, resume the exact saved Transaction first,
        before rejecting its older lease snapshot: journal replay may already
        confirm completion. A known revision conflict can recompute the same
        Completion through the coordinator only with current valid ownership.
        Other unacknowledged confirmed evidence similarly retains one immutable
        Outcome command/receipt while refreshing only a verified lease renewal.

        For uncertain effects, reconcile rather than execute. Expired/replaced
        ownership requires a new reconciliation claim; it does not grant the old
        executor permission to act. A new generation cannot simply relabel old
        evidence without provider reconciliation. Still-uncertain effects stay
        pending and are never released as executable.

        No hot polling, worker startup loop or automatic computation retry is
        introduced by these methods. The outer runtime schedules calls/ticks and
        must retain volatile pending results/identities for process-loss recovery.
        On restart, storage claims expired ownership in reconcile mode; a missing
        in-memory Execution result is not proof the old effect never happened.
        """
        ...
