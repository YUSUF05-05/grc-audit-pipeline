"""common / models / priority: shared types with no infrastructure access."""

from __future__ import annotations

from enum import Enum


class PriorityLevel(str, Enum):
    """Risk treatment execution priority tiers."""

    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    NONE = "NONE"
