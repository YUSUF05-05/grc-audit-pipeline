"""Shared CIA and risk rating calculations."""

from model.backend.risk import RiskRating
from model.backend.system import CIARequirement


def max_impact(requirement: CIARequirement) -> int:
    """Return the highest CIA dimension as overall impact."""
    return max(requirement.C, requirement.I, requirement.A)


def score_to_rating(score: int) -> RiskRating:
    """Map a 1-16 risk score onto the 4x4 matrix severity band."""
    if not 1 <= score <= 16:
        raise ValueError(f"Risk score must be between 1 and 16, got {score}")
    if score <= 3:
        return RiskRating.LOW
    if score <= 6:
        return RiskRating.MEDIUM
    if score <= 9:
        return RiskRating.HIGH
    return RiskRating.CRITICAL
