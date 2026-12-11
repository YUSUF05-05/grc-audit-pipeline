"""Available output envelopes plus their enclosing request's current state."""

from dataclasses import dataclass

from arch.models.api.error import APIError
from arch.models.api.state import ExecutionState
from arch.models.message.data import Data


@dataclass(frozen=True, slots=True)
class Result:
    request_id: str
    state: ExecutionState
    outputs: tuple[Data, ...] = ()
    error: APIError | None = None
