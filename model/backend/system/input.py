"""Input data for this domain or worker."""

from __future__ import annotations

from model.backend.system.asset import Asset
from model.backend.system.control import ExistingControl
from model.backend.system.flow import DataFlow
from model.backend.system.organization import OrganizationContext
from model.backend.system.process import BusinessProcess
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class InformationSystemInput(BaseModel):
    """Root canonical input payload accepted by Stage 1 ingestion and POST /assessments."""

    model_config = ConfigDict(extra="forbid")

    organization_context: OrganizationContext
    business_processes: list[BusinessProcess] = Field(..., min_length=1)
    assets: list[Asset] = Field(..., min_length=1)
    data_flows: list[DataFlow] = Field(default_factory=list)
    existing_controls: list[ExistingControl] = Field(default_factory=list)
