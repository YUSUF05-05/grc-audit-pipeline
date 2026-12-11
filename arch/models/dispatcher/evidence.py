"""Confirmed or uncertain effect information for one claimed action generation."""

from dataclasses import dataclass
from typing import Literal

from arch.models.message.receipt import Receipt
from arch.models.orchestrator.error import CoreError


@dataclass(frozen=True, slots=True)
class Evidence:
    request_id: str
    action_id: str
    generation: int
    kind: Literal["dispatched", "stopped", "projected", "failed", "absent", "uncertain"]
    receipt: Receipt | None = None
    error: CoreError | None = None
    fenced: bool = False
