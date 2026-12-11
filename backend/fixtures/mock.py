"""Loader for the canonical Day-1 mock assessment response."""

from __future__ import annotations

from pathlib import Path

from backend.contracts.domain.assessment.models.response import AssessmentResponse

MOCK_RESPONSE_PATH = (
    Path(__file__).resolve().parents[2] / "examples" / "mock_assessment_response.json"
)


def load_mock_assessment() -> AssessmentResponse:
    """Load and validate the reference mock assessment payload from JSON."""
    raw_json = MOCK_RESPONSE_PATH.read_text(encoding="utf-8")
    return AssessmentResponse.model_validate_json(raw_json)
