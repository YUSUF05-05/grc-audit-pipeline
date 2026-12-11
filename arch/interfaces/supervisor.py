"""Lazy unit registration/startup and delivery-scoped stopping contracts."""

from collections.abc import Awaitable, Callable
from typing import Protocol, runtime_checkable

from arch.interfaces.runner import RunnerInterface
from arch.interfaces.worker import WorkerInterface
from arch.models.supervisor.attempt import Attempt
from arch.models.supervisor.binding import Binding
from arch.models.supervisor.error import SupervisorError
from arch.models.supervisor.registration import Registration
from arch.models.supervisor.status import WorkerStatus


@runtime_checkable
class SupervisorInterface(Protocol):
    """Manage one consumer/runner per registered worker in its ownership scope.

    Models are fields only; implementations validate IDs, module/rules contracts,
    stream/worker identity, binding/header consistency and lifecycle transitions.
    Factories and communication objects are injected separately, never embedded
    in serializable models. Protocol checks establish presence, not guarantees.

    Workers start lazily, drain available inputs and await recv when idle without
    empty-queue polling or per-message wake-up tasks. Registration/binding does not
    start a worker. Startup concurrency must share one in-progress start, and a
    failed/uncertain old instance cannot be restarted while its work may be alive.

    Bindings key (worker_id, actual message_id), not correlation/data ID alone.
    No last-used rules, silent payload conversion or cross-message rule sharing.
    Unknown/unbound input must be gated or staged, never blindly run or discarded.
    Production must register context before destructive consumption, or stage the
    delivery durably while waiting for binding. Bare GenericWorker transfer/recv
    does not provide atomic binding/publication or durable staging; its provider
    must supply that boundary. A lost volatile delivery is not recoverable proof.

    WorkerStatus and Attempt describe runtime activity, not core execution state.
    Quiescence is instance-scoped proof. Local registry state cannot prove that
    another process/old instance stopped; distributed ownership/fencing and durable
    contexts/tombstones remain infrastructure requirements, not protocol behavior.
    """

    async def register(
        self, registration: Registration, communication: WorkerInterface,
        factory: Callable[[], RunnerInterface | Awaitable[RunnerInterface]],
    ) -> Registration | SupervisorError:
        """Record a lazy unit without invoking its factory or consuming input.

        Communication worker ID must match computation.worker_id. Identical
        registration/dependency identities are idempotent; conflicting unit,
        stream, factory or reply/rule configuration must be rejected rather than
        replacing an active unit. Unit owners provide processor/codec behavior
        through their runner factory; no colleague's missing algorithm is added.
        """
        ...

    async def bind(self, binding: Binding) -> Binding | SupervisorError:
        """Pin rules to the actual outgoing Request before processing is eligible.

        Validate target/module, actual header, request/action identity and the
        registration's rules schema/version. Identical binding replay is a no-op;
        conflicting reuse of a delivery ID is rejected. Transfer binds its actual
        new message ID, not the upstream source ID. Bindings never change the
        registration's reply destination and do not wake a sleeping worker.
        """
        ...

    async def ensure(self, workerId: str) -> WorkerStatus | SupervisorError:
        """Start once if needed; return the existing starting/idle/busy instance.

        Invoke/await the registered factory only for the shared lazy start and
        validate runner.registration. An idle consumer stays alive awaiting input,
        so subsequent calls do not spawn extra loops or restart it for each job.
        """
        ...

    async def stop(self, workerId: str, messageId: str) -> Attempt | SupervisorError:
        """Stop only this known delivery, without waking an unused worker.

        Queued/waiting work needs a tombstone/gate preventing future processing or
        sends for that message. Running work uses runner.cancel and retains actual
        work tracking until quiescent. Repeated stop is idempotent. Unknown input,
        an empty queue or missing local task is not proof of quiescence: report
        unknown/quiescent=False or an error. A Stop effect can return stopped
        Evidence only for matching instance/message with quiescent=True. A known
        never-started binding may have instance_id=None if its admission tombstone
        prevents launch; this is local proof, not remote/distributed fencing.
        """
        ...

    async def status(self, workerId: str) -> WorkerStatus | SupervisorError | None:
        """Observe current worker lifecycle without starting it; None if unregistered."""
        ...

    async def attempt(self, workerId: str, messageId: str) -> Attempt | SupervisorError | None:
        """Observe one delivery without consuming tracking or waking any worker."""
        ...
