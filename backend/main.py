"""FastAPI application and live Stages 1-4 REST endpoints for AuditFlow GRC."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from backend.exporters import export_pdf_bytes, export_xlsx_bytes
from backend.models import (
    SCHEMA_VERSION,
    AssessmentResponse,
    CanonicalSystemGraph,
    InformationSystemInput,
)
from backend.pipeline.stage1_ingest import IngestionError, ingest
from backend.pipeline.stage2_threats import match_threats
from backend.pipeline.stage3_risk import score_matched_scenarios
from backend.pipeline.stage4_rtp import (
    build_post_treatment_summary,
    build_rtp_and_audit_cards,
)
from backend.storage import AssessmentStore

API_VERSION = "0.3.0"
FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"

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

_store = AssessmentStore()
_store.seed_mock_if_empty()


def configure_store(
    db_path: Path | str | None = None,
    *,
    seed_mock: bool = True,
) -> AssessmentStore:
    """Point the API at a specific SQLite database path and optionally seed mock data."""
    global _store
    _store = AssessmentStore(db_path=db_path)
    if seed_mock:
        _store.seed_mock_if_empty()
    return _store


def reset_store(*, seed_mock: bool = True) -> None:
    """Clear the active SQLite store and optionally re-seed the reference mock assessment."""
    _store.clear()
    if seed_mock:
        _store.seed_mock_if_empty()


def _get_assessment_or_404(assessment_id: str) -> AssessmentResponse:
    """Fetch a persisted assessment from SQLite or raise HTTP 404."""
    assessment = _store.get(assessment_id)
    if assessment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assessment '{assessment_id}' not found.",
        )
    return assessment


def run_pipeline(
    is_input: InformationSystemInput,
    system_graph: CanonicalSystemGraph,
) -> AssessmentResponse:
    """Execute deterministic Stages 2-4 on a validated IS input and system graph."""
    scenarios = match_threats(is_input, system_graph)
    risks, heatmap, raw_summary = score_matched_scenarios(is_input, scenarios)
    rtp_items, audit_cards = build_rtp_and_audit_cards(
        risks, is_input.organization_context
    )
    summary = build_post_treatment_summary(
        raw_summary, rtp_items, is_input.organization_context
    )
    # Day-5 hook: optional stage5_llm.py prose enrichment with offline fallback goes here.

    return AssessmentResponse(
        schema_version=SCHEMA_VERSION,
        assessment_id=f"ASM-{uuid4().hex[:8].upper()}",
        created_at=datetime.now(timezone.utc),
        organization_context=is_input.organization_context,
        summary=summary,
        system_graph=system_graph,
        risk_evaluation=risks,
        heatmap=heatmap,
        rtp=rtp_items,
        audit_cards=audit_cards,
    )


@app.get("/health", tags=["System"])
def health_check() -> dict[str, str]:
    """Return service health, pipeline mode, and active storage backend."""
    return {
        "status": "ok",
        "version": API_VERSION,
        "stage_mode": "live-stages-1-to-4",
        "storage": "sqlite",
    }


@app.get("/api/v1/assessments", tags=["Assessments"])
def list_assessments() -> list[dict[str, Any]]:
    """List persisted assessments newest-first with executive summary counts."""
    return _store.list_summaries()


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
    """Ingest JSON/YAML IS input, run live Stages 1-4, persist to SQLite, and return artifacts."""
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

    assessment = run_pipeline(is_input, system_graph)
    _store.save(assessment, is_input=is_input)
    return assessment


@app.get(
    "/api/v1/assessments/{assessment_id}",
    response_model=AssessmentResponse,
    tags=["Assessments"],
)
def get_assessment(assessment_id: str) -> AssessmentResponse:
    """Retrieve a persisted assessment JSON payload by ID."""
    return _get_assessment_or_404(assessment_id)


@app.delete(
    "/api/v1/assessments/{assessment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Assessments"],
)
def delete_assessment(assessment_id: str) -> Response:
    """Delete a persisted assessment by ID or raise HTTP 404."""
    if not _store.delete(assessment_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Assessment '{assessment_id}' not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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


if (FRONTEND_DIR / "index.html").is_file():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
