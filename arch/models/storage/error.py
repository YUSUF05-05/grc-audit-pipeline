"""Expected persistence rejection/failure, distinct from computation failures."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StorageError:
    code: str
    message: str
    retryable: bool = False
    request_id: str | None = None
    action_id: str | None = None
    transaction_id: str | None = None
