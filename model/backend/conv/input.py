"""Completed assessment and requested export format."""

from pydantic import BaseModel, ConfigDict

from model.backend.assessment import AssessmentResponse

from .format import ExportFormat


class ExportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assessment: AssessmentResponse
    format: ExportFormat
