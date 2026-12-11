"""Resource decoders and rule-view assembly; no processing algorithms or I/O."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, cast

from pydantic import BaseModel

from backend.contracts.common.models.reference import ContractReference
from backend.contracts.datasets.models.controls import ControlCatalog
from backend.contracts.datasets.models.mappings import MappingCatalog
from backend.contracts.datasets.models.policy import PolicyResource
from backend.contracts.datasets.models.threats import ThreatCatalog
from backend.contracts.modules.enrichment.models.rules import EnrichmentRules
from backend.contracts.modules.export.models.rules import ExportRules
from backend.contracts.modules.matching.models.rules import MatchingRules
from backend.contracts.modules.scoring.models.rules import ScoringRules
from backend.contracts.modules.treatment.models.policy import TreatmentPolicy
from backend.contracts.modules.treatment.models.rules import TreatmentRules
from backend.datasets.models.schema import ResourceSchema
from backend.datasets.models.view import RulesView


def _policy_value(document: PolicyResource) -> BaseModel:
    return document.data


def default_schemas() -> dict[tuple[str, str], ResourceSchema]:
    schemas = {
        (model.__name__, "1.0.0"): ResourceSchema(model)
        for model in (ThreatCatalog, MappingCatalog, ControlCatalog)
    }
    for model in (ScoringRules, TreatmentPolicy, EnrichmentRules, ExportRules):
        schemas[(model.__name__, "1.0.0")] = ResourceSchema(PolicyResource[model], _policy_value)
    return schemas


def _ref(name: str) -> ContractReference:
    return ContractReference(name=name, version="1.0.0")


def _matching(resources: Mapping[str, BaseModel]) -> dict[str, Any]:
    threats = cast(ThreatCatalog, resources["threats"])
    mappings = cast(MappingCatalog, resources["mapping_rules"])
    return {
        "threats": {item.threat_id: item for item in threats.threats},
        "rules": sorted(mappings.rules, key=lambda rule: (rule.priority, rule.rule_id)),
    }


def _treatment(resources: Mapping[str, BaseModel]) -> dict[str, Any]:
    controls = cast(ControlCatalog, resources["controls"])
    return {
        "controls_by_family": {item.control_family: item for item in controls.controls},
        "policy": resources["treatment_policy"],
    }


def _single(resource_id: str) -> Callable[[Mapping[str, BaseModel]], dict[str, Any]]:
    return lambda resources: resources[resource_id].model_dump()


def default_views() -> dict[type[BaseModel], RulesView]:
    return {
        MatchingRules: RulesView({"threats": _ref("ThreatCatalog"), "mapping_rules": _ref("MappingCatalog")}, _matching),
        ScoringRules: RulesView({"scoring_policy": _ref("ScoringRules")}, _single("scoring_policy")),
        TreatmentRules: RulesView({"controls": _ref("ControlCatalog"), "treatment_policy": _ref("TreatmentPolicy")}, _treatment),
        EnrichmentRules: RulesView({"enrichment_policy": _ref("EnrichmentRules")}, _single("enrichment_policy")),
        ExportRules: RulesView({"export_policy": _ref("ExportRules")}, _single("export_policy")),
    }
