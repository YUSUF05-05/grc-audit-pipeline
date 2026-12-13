"""Prepare the matching inputs and return the existing matched scenarios."""

from pathlib import Path

from app.src.common import DATASET_PATH, load_document
from contracts import validate_mapping, validate_threats
from contracts.system import validate_system
from model.backend.matching import MatchingInput, MatchingOutput
from model.dataset import MappingCatalog, ThreatCatalog
from model.src.stream import JSONValue, Request

from .matching import match_threats


Prepared = tuple[MatchingInput, ThreatCatalog, MappingCatalog]


class Matching:
    def __init__(self, dataset_path: Path = DATASET_PATH) -> None:
        self._dataset_path = dataset_path

    def input(self, request: Request, payload: JSONValue) -> Prepared:
        document: object = payload
        if isinstance(payload, dict) and "system" in payload:
            document = {**payload, "system": validate_system(payload["system"])}
        prepared = MatchingInput.model_validate(document)
        threats = validate_threats(load_document(self._dataset_path / "threats.yaml"))
        mapping = validate_mapping(load_document(self._dataset_path / "mapping.yaml"), threats)
        return prepared, threats, mapping

    def process(self, prepared_input: Prepared, rules: None = None) -> MatchingOutput:
        prepared, threats, mapping = prepared_input
        scenarios = match_threats(prepared.system, prepared.system_graph, threats=threats, mapping=mapping)
        return MatchingOutput(scenarios=scenarios)

    def output(self, result: MatchingOutput) -> JSONValue:
        return result.model_dump(mode="json")
