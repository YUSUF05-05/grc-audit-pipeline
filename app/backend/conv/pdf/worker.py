"""Render an assessment with the existing PDF exporter."""

from app.backend.conv import render_output
from contracts.assessment import validate_assessment
from model.backend.conv import ExportInput, RenderedArtifact
from model.src.stream import JSONValue, Request

from .pdf import export_pdf_bytes


class PDF:
    def input(self, request: Request, payload: JSONValue) -> ExportInput:
        prepared = ExportInput.model_validate(payload)
        if prepared.format != "pdf":
            raise ValueError("The PDF worker requires format 'pdf'.")
        validate_assessment(prepared.assessment)
        return prepared

    def process(self, prepared_input: ExportInput, rules: None = None) -> RenderedArtifact:
        assessment = prepared_input.assessment
        return RenderedArtifact(
            format=prepared_input.format,
            filename=f"auditflow_{assessment.assessment_id}.pdf",
            content=export_pdf_bytes(assessment),
        )

    def output(self, result: RenderedArtifact) -> JSONValue:
        return render_output(result, "application/pdf")
