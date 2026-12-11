"""common / models / rating: shared types with no infrastructure access."""

from __future__ import annotations

from enum import Enum


class RiskRating(str, Enum):
    """4x4 risk matrix severity bands."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"
