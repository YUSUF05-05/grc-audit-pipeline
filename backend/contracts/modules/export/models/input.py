"""modules / export / models / input: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.contracts.modules.export.models.format import ExportFormat


class ExportInput(ContractModel):
    assessment: AssessmentResponse
    format: ExportFormat
