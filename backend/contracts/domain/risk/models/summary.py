"""domain / risk / models / summary: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class AssessmentSummary(BaseModel):
    """Executive risk counts derived deterministically from evaluated risks and RTP."""

    model_config = ConfigDict(extra="forbid")

    total_risks: int = Field(..., ge=0)
    critical_count: int = Field(..., ge=0)
    high_count: int = Field(..., ge=0)
    medium_count: int = Field(..., ge=0)
    low_count: int = Field(..., ge=0)
    above_appetite_count: int = Field(..., ge=0)
    post_treatment_above_appetite_count: int = Field(..., ge=0)
