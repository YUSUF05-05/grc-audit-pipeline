"""Instruction for runtime to forward data through the explicit chosen binding."""

from dataclasses import dataclass

from arch.models.message.data import Data
from arch.models.message.request import Request


@dataclass(frozen=True, slots=True)
class Transfer:
    action_id: str
    phase_id: str
    target_worker_id: str
    request: Request
    data: Data
    rules: Data
