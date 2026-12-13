"""Render an assessment with the existing Excel exporter."""

from app.backend.conv import render_output
from contracts.assessment import validate_assessment
from model.backend.conv import ExportInput, RenderedArtifact
from model.src.stream import JSONValue, Request

from .excel import export_xlsx_bytes


class Excel:
    def input(self, request: Request, payload: JSONValue) -> ExportInput:
        prepared = ExportInput.model_validate(payload)
        if prepared.format != "xlsx":
            raise ValueError("The Excel worker requires format 'xlsx'.")
        validate_assessment(prepared.assessment)
        return prepared

    def process(self, prepared_input: ExportInput, rules: None = None) -> RenderedArtifact:
        assessment = prepared_input.assessment
        return RenderedArtifact(
            format=prepared_input.format,
            filename=f"auditflow_{assessment.assessment_id}.xlsx",
            content=export_xlsx_bytes(assessment),
        )

    def output(self, result: RenderedArtifact) -> JSONValue:
        return render_output(result, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
