"""FastAPI application and Day-2 REST endpoints for AuditFlow GRC."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from backend.exporters import export_pdf_bytes, export_xlsx_bytes
from backend.models import (
    AssessmentResponse,
    AssessmentSummary,
    CanonicalSystemGraph,
    InformationSystemInput,
    RiskRating,
    load_mock_assessment,
)
from backend.pipeline.stage1_ingest import IngestionError, ingest

API_VERSION = "0.2.0"

_raw_origins = os.getenv("CORS_ORIGINS", "*").strip()
_cors_origins = (
    ["*"]
    if _raw_origins == "*"
    else [origin.strip() for origin in _raw_origins.split(",") if origin.strip()]
)

app = FastAPI(
    title="AuditFlow GRC API",
    description="Automated IS Architecture-to-GRC Audit & Risk Pipeline API.",
    version=API_VERSION,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Day-2 in-memory assessment store (upgraded to SQLite on Day 3).
_ASSESSMENTS: dict[str, AssessmentResponse] = {}


def reset_store() -> None:
    """Reset the in-memory store and pre-seed the reference mock assessment."""
    _ASSESSMENTS.clear()
    mock = load_mock_assessment()
    _ASSESSMENTS[mock.assessment_id] = mock


reset_store()


def _get_assessment_or_404(assessment_id: str) -> AssessmentResponse:
    """Fetch a persisted assessment by ID or raise HTTP 404."""
    assessment = _ASSESSMENTS.get(assessment_id)
    if assessment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assessment '{assessment_id}' not found.",
        )
    return assessment


def _build_day2_mock_response(
    is_input: InformationSystemInput,
    system_graph: CanonicalSystemGraph,
) -> AssessmentResponse:
    """Build a schema-valid Day-2 response combining real Stage 1 output with mock Stages 2-4."""
    template = load_mock_assessment()
    threshold = is_input.organization_context.risk_appetite_threshold

    risks = [
        risk.model_copy(update={"exceeds_appetite": risk.score >= threshold})
        for risk in template.risk_evaluation
    ]
    summary = AssessmentSummary(
        total_risks=len(risks),
        critical_count=sum(1 for r in risks if r.rating == RiskRating.CRITICAL),
        high_count=sum(1 for r in risks if r.rating == RiskRating.HIGH),
        medium_count=sum(1 for r in risks if r.rating == RiskRating.MEDIUM),
        low_count=sum(1 for r in risks if r.rating == RiskRating.LOW),
        above_appetite_count=sum(1 for r in risks if r.score >= threshold),
        post_treatment_above_appetite_count=sum(
            1 for item in template.rtp if item.residual_score >= threshold
        ),
    )

    return AssessmentResponse(
        schema_version=template.schema_version,
        assessment_id=f"ASM-{uuid4().hex[:8].upper()}",
        created_at=datetime.now(timezone.utc),
        organization_context=is_input.organization_context,
        summary=summary,
        system_graph=system_graph,
        risk_evaluation=risks,
        heatmap=template.heatmap,
        rtp=template.rtp,
        audit_cards=template.audit_cards,
    )


@app.get("/health", tags=["System"])
def health_check() -> dict[str, str]:
    """Return service health and current pipeline integration mode."""
    return {
        "status": "ok",
        "version": API_VERSION,
        "stage_mode": "day2-mock",
    }


@app.get("/api/v1/assessments", tags=["Assessments"])
def list_assessments() -> list[dict[str, Any]]:
    """List stored assessments newest-first with executive summary counts."""
    ordered = sorted(
        _ASSESSMENTS.values(),
        key=lambda item: item.created_at,
        reverse=True,
    )
    return [
        {
            "assessment_id": item.assessment_id,
            "created_at": item.created_at,
            "organization_name": item.organization_context.name,
            "sector": item.organization_context.sector,
            "total_risks": item.summary.total_risks,
            "critical_count": item.summary.critical_count,
            "high_count": item.summary.high_count,
            "above_appetite_count": item.summary.above_appetite_count,
        }
        for item in ordered
    ]


@app.post(
    "/api/v1/assessments",
    status_code=status.HTTP_201_CREATED,
    response_model=AssessmentResponse,
    tags=["Assessments"],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": InformationSystemInput.model_json_schema()
                },
                "application/x-yaml": {"schema": {"type": "string"}},
                "text/yaml": {"schema": {"type": "string"}},
            },
        }
    },
)
async def create_assessment(request: Request) -> AssessmentResponse:
    """Ingest canonical JSON/YAML IS input, run Stage 1, and return assessment artifacts."""
    raw_body = await request.body()
    content_type = request.headers.get("content-type")

    try:
        is_input, system_graph = ingest(raw_body, content_type=content_type)
    except IngestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.errors(),
        ) from exc

    assessment = _build_day2_mock_response(is_input, system_graph)
    _ASSESSMENTS[assessment.assessment_id] = assessment
    return assessment


@app.get(
    "/api/v1/assessments/{assessment_id}",
    response_model=AssessmentResponse,
    tags=["Assessments"],
)
def get_assessment(assessment_id: str) -> AssessmentResponse:
    """Retrieve a persisted assessment JSON payload by ID."""
    return _get_assessment_or_404(assessment_id)


@app.get("/api/v1/assessments/{assessment_id}/export/pdf", tags=["Exports"])
def export_assessment_pdf(assessment_id: str) -> Response:
    """Compile and stream the executive PDF audit report for an assessment."""
    assessment = _get_assessment_or_404(assessment_id)
    pdf_bytes = export_pdf_bytes(assessment)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="auditflow_{assessment_id}.pdf"'
        },
    )


@app.get("/api/v1/assessments/{assessment_id}/export/xlsx", tags=["Exports"])
def export_assessment_xlsx(assessment_id: str) -> Response:
    """Compile and stream the multi-tab Excel Risk Register for an assessment."""
    assessment = _get_assessment_or_404(assessment_id)
    xlsx_bytes = export_xlsx_bytes(assessment)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="auditflow_{assessment_id}.xlsx"'
        },
    )
