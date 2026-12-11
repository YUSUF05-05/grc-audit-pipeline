"""domain / system / models / control: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.family import ControlFamily
from backend.contracts.domain.system.validation import _UPPER_SNAKE_CASE_RE
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator


class ExistingControl(BaseModel):
    """Existing security control family and current maturity score (0-4)."""

    model_config = ConfigDict(extra="forbid")

    control_family: str = Field(..., min_length=1)
    maturity: int = Field(..., ge=0, le=4)
    description: str = Field(default="")
    asset_ids: list[str] = Field(
        default_factory=list,
        description="Optional asset scope; empty list applies organization-wide.",
    )

    @field_validator("control_family")
    @classmethod
    def validate_control_family(cls, value: str) -> str:
        """Accept standard ControlFamily values or custom UPPER_SNAKE_CASE identifiers."""
        cleaned = value.strip()
        if cleaned in {member.value for member in ControlFamily}:
            return cleaned
        if _UPPER_SNAKE_CASE_RE.match(cleaned):
            return cleaned
        raise ValueError(
            f"Control family '{value}' must be a standard ControlFamily or UPPER_SNAKE_CASE identifier."
        )
