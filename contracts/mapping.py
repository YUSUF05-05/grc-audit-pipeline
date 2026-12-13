"""Validate the parsed threat mapping rules."""

from model.dataset import MappingCatalog, ThreatCatalog

from .validation import ensure_unique_ids


def _normalize_exposures(rule: object) -> object:
    if not isinstance(rule, dict) or not isinstance(rule.get("exposures"), list):
        return rule
    return {
        **rule,
        "exposures": [item.strip().lower() if isinstance(item, str) else item for item in rule["exposures"]],
    }


def validate_mapping(document: object, threats: ThreatCatalog) -> MappingCatalog:
    # Preserve the legacy acceptance of exposure names with mixed case or surrounding whitespace.
    if isinstance(document, dict) and isinstance(rules := document.get("rules"), list):
        document = {**document, "rules": [_normalize_exposures(rule) for rule in rules]}

    catalog = MappingCatalog.model_validate(document)
    ensure_unique_ids([rule.rule_id for rule in catalog.rules], "mapping_rule")

    threat_ids = {threat.threat_id for threat in threats.threats}
    for rule in catalog.rules:
        if rule.threat_id not in threat_ids:
            raise ValueError(f"Rule '{rule.rule_id}' references unknown threat '{rule.threat_id}'.")
    return catalog
