"""Validate the parsed control catalog."""

from model.dataset import ControlCatalog

from .validation import ensure_unique_ids


def validate_controls(document: object) -> ControlCatalog:
    catalog = ControlCatalog.model_validate(document)
    ensure_unique_ids([control.control_id for control in catalog.controls], "control")
    ensure_unique_ids([control.control_family for control in catalog.controls], "control_family")
    return catalog
