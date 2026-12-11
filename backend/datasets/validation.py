"""Unambiguous YAML parsing and package-level referential validation."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import yaml
from pydantic import BaseModel

from backend.contracts.datasets.models.controls import ControlCatalog
from backend.contracts.datasets.models.mappings import MappingCatalog
from backend.contracts.datasets.models.threats import ThreatCatalog
from backend.datasets.errors import DatasetValidationError


class _UniqueKeyLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                if key in result:
                    raise DatasetValidationError(f"Duplicate YAML key: {key!r}.")
                result[key] = self.construct_object(value_node, deep=deep)
            except TypeError as exc:
                raise DatasetValidationError("YAML mapping keys must be scalar values.") from exc
        return result


def parse_document(content: bytes, label: str) -> dict[str, Any]:
    try:
        value = yaml.load(content, Loader=_UniqueKeyLoader)
    except (yaml.YAMLError, UnicodeError, DatasetValidationError) as exc:
        raise DatasetValidationError(f"Invalid YAML in {label}: {exc}") from exc
    if not isinstance(value, dict):
        raise DatasetValidationError(f"{label} must contain a YAML mapping.")
    return value


def validate_catalog_links(resources: Mapping[str, BaseModel]) -> None:
    threats = {}
    controls = {}
    mappings = []
    rule_ids = set()
    control_ids = set()
    for document in resources.values():
        if isinstance(document, ThreatCatalog):
            for threat in document.threats:
                if threat.threat_id in threats:
                    raise DatasetValidationError(f"Duplicate threat ID across resources: {threat.threat_id}.")
                threats[threat.threat_id] = threat
        elif isinstance(document, ControlCatalog):
            for control in document.controls:
                if control.control_family in controls or control.control_id in control_ids:
                    raise DatasetValidationError(f"Duplicate control across resources: {control.control_id}.")
                controls[control.control_family] = control
                control_ids.add(control.control_id)
        elif isinstance(document, MappingCatalog):
            for rule in document.rules:
                if rule.rule_id in rule_ids:
                    raise DatasetValidationError(f"Duplicate rule ID across resources: {rule.rule_id}.")
                rule_ids.add(rule.rule_id)
                mappings.append(rule)
    for rule in mappings:
        if rule.threat_id not in threats:
            raise DatasetValidationError(f"Rule '{rule.rule_id}' references unknown threat '{rule.threat_id}'.")
    if controls:
        for threat in threats.values():
            if threat.control_family not in controls:
                raise DatasetValidationError(f"Threat '{threat.threat_id}' references unknown control family '{threat.control_family}'.")
