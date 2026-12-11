"""Internal decision/execution error data; API adapters project public errors."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CoreError:
    code: str
    message: str
    retryable: bool = False
