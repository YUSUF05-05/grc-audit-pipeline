"""Validate the parsed threat catalog."""

from model.dataset import ControlCatalog, ThreatCatalog

from .validation import ensure_unique_ids


def validate_threats(document: object, controls: ControlCatalog | None = None) -> ThreatCatalog:
    catalog = ThreatCatalog.model_validate(document)
    ensure_unique_ids([threat.threat_id for threat in catalog.threats], "threat")

    if controls is not None:
        families = {control.control_family for control in controls.controls}
        for threat in catalog.threats:
            if threat.control_family not in families:
                raise ValueError(
                    f"Threat '{threat.threat_id}' references unknown control family '{threat.control_family}'."
                )
    return catalog
