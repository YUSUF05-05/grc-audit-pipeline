"""Existing controls on the information system."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field, StringConstraints
from typing import Annotated


class ExistingControl(BaseModel):
    """Existing security control family and current maturity score (0-4)."""

    model_config = ConfigDict(extra="forbid")

    control_family: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Z][A-Z0-9_]*$")]
    maturity: int = Field(..., ge=0, le=4)
    description: str = Field(default="")
    asset_ids: list[str] = Field(
        default_factory=list,
        description="Optional asset scope; empty list applies organization-wide.",
    )
