"""Runtime coordination rejection, distinct from core and persistence errors."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CoordinationError:
    code: str
    message: str
    retryable: bool = False
