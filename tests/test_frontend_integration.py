"""Integration tests verifying FastAPI serves the frontend UI alongside all API routes."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.main import app, configure_store
from backend.models import AssessmentResponse

REPO_ROOT = Path(__file__).resolve().parents[1]
WEBAPP_YAML_PATH = REPO_ROOT / "examples" / "is_webapp_cloud.yaml"


@pytest.fixture(autouse=True)
def _isolated_store(tmp_path: Path) -> None:
    """Provide an isolated SQLite DB before each frontend integration test."""
    configure_store(tmp_path / "frontend_integration.db", seed_mock=True)


def test_frontend_html_and_static_assets_are_served() -> None:
    client = TestClient(app)

    root = client.get("/")
    assert root.status_code == 200
    assert "text/html" in root.headers["content-type"]
    assert "AuditFlow" in root.text
    assert "worker.js" in root.text
    assert "yaml-upload" in root.text
    assert "history-list" in root.text

    for asset_path in (
        "/worker.js",
        "/api/jobs.js",
        "/views/form.js",
        "/views/results.js",
        "/styles/base.css",
        "/styles/results.css",
        "/assets/blueprint.webp",
    ):
        resp = client.get(asset_path)
        assert resp.status_code == 200, f"Expected 200 for {asset_path}, got {resp.status_code}"


def test_static_mount_does_not_shadow_api_or_docs() -> None:
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    listing = client.get("/api/v1/assessments")
    assert listing.status_code == 200
    assert any(item["assessment_id"] == "ASM-MOCK-001" for item in listing.json())


def test_browser_yaml_upload_history_and_export_flow() -> None:
    client = TestClient(app)

    created = client.post(
        "/api/v1/assessments",
        content=WEBAPP_YAML_PATH.read_bytes(),
        headers={"Content-Type": "application/x-yaml"},
    )
    assert created.status_code == 201
    assessment = AssessmentResponse.model_validate(created.json())

    # Appears in history list and retrieves full graph for Architecture tab
    history_ids = [row["assessment_id"] for row in client.get("/api/v1/assessments").json()]
    assert assessment.assessment_id in history_ids

    fetched = AssessmentResponse.model_validate(
        client.get(f"/api/v1/assessments/{assessment.assessment_id}").json()
    )
    assert len(fetched.system_graph.nodes) == 7
    assert len(fetched.system_graph.edges) == 6
    assert any(edge.crosses_trust_boundary for edge in fetched.system_graph.edges)

    # Export endpoints stream valid PDF and Excel directly
    pdf_resp = client.get(f"/api/v1/assessments/{assessment.assessment_id}/export/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.content[:5] == b"%PDF-"

    xlsx_resp = client.get(f"/api/v1/assessments/{assessment.assessment_id}/export/xlsx")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    for tab in ("Summary", "Risk_Eval", "RTP", "Control_Cards", "Heatmap"):
        assert tab in wb.sheetnames
