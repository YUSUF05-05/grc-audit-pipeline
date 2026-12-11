"""Source of one phase's opaque input envelope."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Source:
    origin: Literal["submission", "phase"]
    phase_id: str | None = None
