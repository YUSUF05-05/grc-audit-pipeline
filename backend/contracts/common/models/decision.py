"""common / models / decision: shared types with no infrastructure access."""

from __future__ import annotations

from enum import Enum


class TreatmentDecision(str, Enum):
    """ISO/IEC 27005 risk treatment options."""

    MITIGATE = "Mitigate"
    TRANSFER = "Transfer"
    MITIGATE_TRANSFER = "Mitigate + Transfer"
    AVOID = "Avoid"
    ACCEPT = "Accept"
