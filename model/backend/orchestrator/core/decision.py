"""The next operation and destination selected by Core."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    operation: str | None = None
    dest: str | None = None
