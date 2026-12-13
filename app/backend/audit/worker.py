"""Prepare the system graph and assemble the finished assessment."""

from datetime import datetime, timezone

from app.backend.treatment import build_post_treatment_summary
from contracts.assessment import validate_assessment
from contracts.system import validate_system
from model.backend.assessment import AssessmentResponse
from model.backend.system import InformationSystemInput
from model.src.stream import JSONValue, Request

from .graph import build_system_graph


class Intake:
    def input(self, request: Request, payload: JSONValue) -> InformationSystemInput:
        return validate_system(payload)

    def process(self, prepared_input: InformationSystemInput, rules: None = None) -> JSONValue:
        return {
            "system": prepared_input.model_dump(mode="json"),
            "system_graph": build_system_graph(prepared_input).model_dump(mode="json"),
        }

    def output(self, result: JSONValue) -> JSONValue:
        return result


class Assemble:
    def input(self, request: Request, payload: JSONValue) -> AssessmentResponse:
        if not isinstance(payload, dict):
            raise ValueError("Assessment fields must be a JSON object.")
        return AssessmentResponse.model_validate({
            **payload, "assessment_id": f"ASM-{request.job_id.upper()}", "created_at": datetime.now(timezone.utc),
        })

    def process(self, prepared_input: AssessmentResponse, rules: None = None) -> AssessmentResponse:
        summary = build_post_treatment_summary(
            prepared_input.summary, prepared_input.rtp, prepared_input.organization_context,
        )
        assessment = prepared_input.model_copy(update={"summary": summary})
        validate_assessment(assessment)
        return assessment

    def output(self, result: AssessmentResponse) -> JSONValue:
        return result.model_dump(mode="json")
