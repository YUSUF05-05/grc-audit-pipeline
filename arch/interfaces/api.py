"""Generic API contract; implementations supply persistence and orchestration."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Protocol, runtime_checkable

from arch.models.api.acceptance import Acceptance
from arch.models.api.cancellation import Cancellation
from arch.models.api.error import APIError
from arch.models.api.event import Event
from arch.models.api.result import Result
from arch.models.api.status import Status
from arch.models.api.submission import Submission
from arch.models.message.data import Data


@runtime_checkable
class APIInterface(Protocol):
    """External operations with no worker IDs, queue bindings or HTTP assumptions.

    Expected rejections use APIError. Cancellation requests are propagated;
    unexpected implementation/infrastructure exceptions may also propagate.
    Runtime protocol checks establish member presence only.
    """

    async def submit(self, req: Submission, data: Data) -> Acceptance | APIError:
        """Record an operation and its payload before returning acceptance.

        The same idempotency key and equivalent operation/payload return the
        original acceptance. Conflicting reuse is rejected, never resubmitted.
        """
        ...

    async def status(self, requestId: str) -> Status | APIError:
        """Read recorded state; do not consume a worker delivery."""
        ...

    async def result(self, requestId: str) -> Result | APIError:
        """Read available outputs, which can be empty or partial while pending."""
        ...

    async def cancel(self, requestId: str, reason: str | None = None) -> Cancellation | APIError:
        """Record cancellation intent; the receipt does not mean already cancelled."""
        ...

    def events(self, requestId: str, *, after: int = 0) -> AsyncIterator[Event | APIError]:
        """Observe recorded events strictly after a nonnegative sequence cursor.

        Implementations normally use an async generator, consumed with async for.
        History is per request and independent for each subscriber. An expected
        subscription rejection yields one APIError and closes the iterator.
        Observing events never removes the orchestrator's internal messages.
        """
        ...
