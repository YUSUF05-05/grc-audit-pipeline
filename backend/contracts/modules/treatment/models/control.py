"""modules / treatment / models / control: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class ControlDefinition(BaseModel):
    """Canonical control playbook entry loaded from knowledge_base/controls.yaml."""

    model_config = ConfigDict(extra="forbid")

    control_id: str = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    owner_role: str = Field(..., min_length=1)
    target_maturity: int = Field(..., ge=1, le=4)
    iso_27001_controls: list[str] = Field(..., min_length=1)
    cis_v8_controls: list[str] = Field(..., min_length=1)
    implementation_actions: str = Field(..., min_length=1)
    engineering_steps: list[str] = Field(..., min_length=1)
    verification_checklist: list[str] = Field(..., min_length=1)
    kpis_kris: list[str] = Field(..., min_length=1)
