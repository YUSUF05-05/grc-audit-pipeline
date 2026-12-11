"""domain / system / models / organization: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class OrganizationContext(BaseModel):
    """Organizational metadata, compliance targets, and risk appetite threshold."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Target Organization", min_length=1)
    sector: str = Field(..., min_length=1)
    compliance_targets: list[str] = Field(default_factory=list)
    risk_appetite_threshold: int = Field(
        default=6,
        ge=1,
        le=16,
        description="Scores >= threshold require mandatory treatment; scores < threshold are acceptable.",
    )
