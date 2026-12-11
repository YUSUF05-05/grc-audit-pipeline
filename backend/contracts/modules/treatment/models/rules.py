"""modules / treatment / models / rules: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.modules.treatment.models.control import ControlDefinition
from backend.contracts.modules.treatment.models.policy import TreatmentPolicy
from pydantic import model_validator


class TreatmentRules(ContractModel):
    controls_by_family: dict[str, ControlDefinition]
    policy: TreatmentPolicy

    @model_validator(mode="after")
    def validate_control_keys(self) -> TreatmentRules:
        _ensure_unique_ids([c.control_id for c in self.controls_by_family.values()], "control")
        for family, control in self.controls_by_family.items():
            if family != control.control_family:
                raise ValueError(f"Control key '{family}' does not match '{control.control_family}'.")
        return self
