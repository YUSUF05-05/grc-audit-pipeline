"""Evaluated risk data."""

from __future__ import annotations

from model.backend.risk.rating import RiskRating
from model.backend.system.cia import CIARequirement
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class RiskItem(BaseModel):
    """Evaluated threat scenario scored deterministically on the 4x4 ISO 27005 matrix."""

    model_config = ConfigDict(extra="forbid")

    risk_id: str = Field(..., min_length=1)
    layer: str = Field(..., min_length=1)
    target_asset_ids: list[str] = Field(..., min_length=1)
    target_asset_label: str = Field(..., min_length=1)
    threat_id: str = Field(..., min_length=1)
    threat_title: str = Field(..., min_length=1)
    scenario_description: str = Field(..., min_length=1)
    taxonomy_refs: list[str] = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)
    existing_control_summary: str = Field(..., min_length=1)
    control_maturity: int = Field(..., ge=0, le=4)
    cia_impact: CIARequirement
    impact: int = Field(..., ge=1, le=4)
    base_likelihood: int = Field(..., ge=1, le=4)
    likelihood: int = Field(..., ge=1, le=4)
    score: int = Field(..., ge=1, le=16)
    rating: RiskRating
    exceeds_appetite: bool
