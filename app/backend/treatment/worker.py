"""Prepare treatment inputs and return the existing plan and audit cards."""

from pathlib import Path

from app.src.common import DATASET_PATH, load_document
from contracts import validate_controls
from contracts.risk import validate_residual, validate_risk
from model.backend.treatment import TreatmentInput, TreatmentOutput
from model.dataset import ControlCatalog
from model.src.stream import JSONValue, Request

from .treatment import build_rtp_and_audit_cards


Prepared = tuple[TreatmentInput, ControlCatalog]


class Treatment:
    def __init__(self, dataset_path: Path = DATASET_PATH) -> None:
        self._dataset_path = dataset_path

    def input(self, request: Request, payload: JSONValue) -> Prepared:
        prepared = TreatmentInput.model_validate(payload)
        for risk in prepared.risk_evaluation:
            validate_risk(risk)
        controls = validate_controls(load_document(self._dataset_path / "controls.yaml"))
        return prepared, controls

    def process(self, prepared_input: Prepared, rules: None = None) -> TreatmentOutput:
        prepared, controls = prepared_input
        controls_by_family = {control.control_family: control for control in controls.controls}
        rtp, cards = build_rtp_and_audit_cards(
            prepared.risk_evaluation, prepared.organization_context, controls_by_family,
        )
        return TreatmentOutput(rtp=rtp, audit_cards=cards)

    def output(self, result: TreatmentOutput) -> JSONValue:
        for item in result.rtp:
            validate_residual(item)
        return result.model_dump(mode="json")
