"""domain / system / models / input: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.domain.system.models.asset import Asset
from backend.contracts.domain.system.models.control import ExistingControl
from backend.contracts.domain.system.models.flow import DataFlow
from backend.contracts.domain.system.models.organization import OrganizationContext
from backend.contracts.domain.system.models.process import BusinessProcess
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import model_validator


class InformationSystemInput(BaseModel):
    """Root canonical input payload accepted by Stage 1 ingestion and POST /assessments."""

    model_config = ConfigDict(extra="forbid")

    organization_context: OrganizationContext
    business_processes: list[BusinessProcess] = Field(..., min_length=1)
    assets: list[Asset] = Field(..., min_length=1)
    data_flows: list[DataFlow] = Field(default_factory=list)
    existing_controls: list[ExistingControl] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_cross_references(self) -> InformationSystemInput:
        """Validate unique IDs and referential integrity across assets, flows, and controls."""
        _ensure_unique_ids([proc.id for proc in self.business_processes], "business_process")
        asset_ids = [asset.id for asset in self.assets]
        _ensure_unique_ids(asset_ids, "asset")
        asset_id_set = set(asset_ids)

        for idx, flow in enumerate(self.data_flows):
            if flow.src == flow.dst:
                raise ValueError(
                    f"DataFlow[{idx}] cannot be a self-loop ('{flow.src}' -> '{flow.dst}')."
                )
            if flow.src not in asset_id_set and flow.dst not in asset_id_set:
                raise ValueError(
                    f"DataFlow[{idx}] ('{flow.src}' -> '{flow.dst}') must reference at least one declared asset."
                )

        for idx, control in enumerate(self.existing_controls):
            unknown_assets = [aid for aid in control.asset_ids if aid not in asset_id_set]
            if unknown_assets:
                raise ValueError(
                    f"ExistingControl[{idx}] references unknown asset_ids: {', '.join(unknown_assets)}"
                )

        return self
