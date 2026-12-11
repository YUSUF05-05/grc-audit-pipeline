"""domain / system / models / asset: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.asset import AssetType
from backend.contracts.common.models.exposure import ExposureLevel
from backend.contracts.domain.system.models.cia import CIARequirement
from backend.contracts.domain.system.validation import _SNAKE_CASE_RE
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import field_validator
from typing import Optional


class Asset(BaseModel):
    """Technical or organizational asset in the target information system."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    name: str = Field(default="")
    type: str = Field(..., min_length=1)
    exposure: ExposureLevel
    cia_req: CIARequirement
    tech_stack: str = Field(..., min_length=1)
    trust_zone: Optional[str] = None

    @field_validator("type")
    @classmethod
    def validate_asset_type(cls, value: str) -> str:
        """Accept standard AssetType values or custom lowercase snake_case types."""
        cleaned = value.strip()
        if cleaned in {member.value for member in AssetType}:
            return cleaned
        if _SNAKE_CASE_RE.match(cleaned):
            return cleaned
        raise ValueError(
            f"Asset type '{value}' must be a standard AssetType or lowercase snake_case identifier."
        )

    @field_validator("exposure", mode="before")
    @classmethod
    def normalize_exposure(cls, value: object) -> object:
        """Normalize exposure strings and map legacy 'restricted' to 'air_gapped'."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized == "restricted":
                return ExposureLevel.AIR_GAPPED.value
            return normalized
        return value
