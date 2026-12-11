"""domain / system / models / cia: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class CIARequirement(BaseModel):
    """Confidentiality, Integrity, and Availability ratings on a 1-4 scale."""

    model_config = ConfigDict(extra="forbid")

    C: int = Field(..., ge=1, le=4, description="Confidentiality requirement (1-4)")
    I: int = Field(..., ge=1, le=4, description="Integrity requirement (1-4)")
    A: int = Field(..., ge=1, le=4, description="Availability requirement (1-4)")

    @property
    def max_impact(self) -> int:
        """Return the highest CIA dimension as overall impact."""
        return max(self.C, self.I, self.A)
