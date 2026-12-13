"""Run the existing risk scorer as a computation worker."""

from contracts.system import validate_system
from model.backend.scoring import ScoringInput, ScoringOutput
from model.src.stream import JSONValue, Request

from .scoring import score_matched_scenarios


class Scoring:
    def input(self, request: Request, payload: JSONValue) -> ScoringInput:
        document: object = payload
        if isinstance(payload, dict) and "system" in payload:
            document = {**payload, "system": validate_system(payload["system"])}
        return ScoringInput.model_validate(document)

    def process(self, prepared_input: ScoringInput, rules: None = None) -> ScoringOutput:
        risks, heatmap, summary = score_matched_scenarios(prepared_input.system, prepared_input.scenarios)
        return ScoringOutput(risk_evaluation=risks, heatmap=heatmap, summary=summary)

    def output(self, result: ScoringOutput) -> JSONValue:
        return result.model_dump(mode="json")
