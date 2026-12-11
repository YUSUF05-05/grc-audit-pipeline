"""domain / treatment / models / card: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.priority import PriorityLevel
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class ControlAuditCard(BaseModel):
    """Actionable engineering & audit verification card generated per treated risk."""

    model_config = ConfigDict(extra="forbid")

    card_id: str = Field(..., min_length=1)
    risk_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    priority: PriorityLevel
    mandatory: bool = True
    iso_27001_controls: list[str] = Field(..., min_length=1)
    cis_v8_controls: list[str] = Field(..., min_length=1)
    target_assets: list[str] = Field(..., min_length=1)
    engineering_steps: list[str] = Field(..., min_length=1)
    verification_checklist: list[str] = Field(..., min_length=1)
    kpis_kris: list[str] = Field(..., min_length=1)
    narrative_enriched: bool = False
