"""modules / matching / models / rules: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.validation import _ensure_unique_ids
from backend.contracts.modules.matching.models.rule import MappingRule
from backend.contracts.modules.matching.models.threat import ThreatDefinition
from pydantic import model_validator


class MatchingRules(ContractModel):
    threats: dict[str, ThreatDefinition]
    rules: list[MappingRule]

    @model_validator(mode="after")
    def validate_rule_references(self) -> MatchingRules:
        for key, threat in self.threats.items():
            if key != threat.threat_id:
                raise ValueError(f"Threat key '{key}' does not match '{threat.threat_id}'.")
        _ensure_unique_ids([rule.rule_id for rule in self.rules], "mapping_rule")
        for rule in self.rules:
            if rule.threat_id not in self.threats:
                raise ValueError(f"Rule '{rule.rule_id}' references unknown threat '{rule.threat_id}'.")
        return self
