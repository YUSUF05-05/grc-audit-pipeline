"""One API execution/action's rules bound to its actual outgoing delivery header."""

from dataclasses import dataclass

from arch.models.message.data import Data
from arch.models.message.request import Request


@dataclass(frozen=True, slots=True)
class Binding:
    request_id: str
    action_id: str
    request: Request
    rules: Data
