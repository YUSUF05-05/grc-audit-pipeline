"""Day-3 tests: live Stages 1-4 FastAPI pipeline, SQLite persistence, and determinism."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.main import (
    app,
    configure_store,
)
from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.storage import AssessmentStore

REPO_ROOT = Path(__file__).resolve().parents[1]
WEBAPP_YAML_PATH = REPO_ROOT / "examples" / "is_webapp_cloud.yaml"


@pytest.fixture
def isolated_db(tmp_path: Path) -> Path:
    """Configure FastAPI to use an isolated temporary SQLite database per test."""
    db_path = tmp_path / "auditflow_live_test.db"
    configure_store(db_path, seed_mock=True)
    return db_path


def _healthcare_json_payload() -> dict:
    """Return a distinct Healthcare IS architecture for generality testing."""
    return {
        "organization_context": {
            "name": "Atlas University Hospital",
            "sector": "Healthcare",
            "compliance_targets": ["ISO27001", "HIPAA"],
            "risk_appetite_threshold": 6,
        },
        "business_processes": [
            {
                "id": "PRC-HC-01",
                "name": "Electronic Health Record Access",
                "criticality": 4,
                "rto_hours": 2,
            }
        ],
        "assets": [
            {
                "id": "HC-PORTAL",
                "name": "Patient Appointment Portal",
                "type": "web_api",
                "exposure": "internet",
                "cia_req": {"C": 4, "I": 3, "A": 3},
                "tech_stack": "FastAPI / React",
            },
            {
                "id": "HC-ERP",
                "name": "Hospital ERP Core",
                "type": "erp",
                "exposure": "internal",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "SAP Healthcare / Oracle DB",
            },
        ],
        "data_flows": [
            {
                "src": "Internet_Users",
                "dst": "HC-PORTAL",
                "protocol": "HTTPS",
                "auth": "JWT",
                "data_class": "PHI",
            },
            {
                "src": "HC-PORTAL",
                "dst": "HC-ERP",
                "protocol": "HTTPS",
                "auth": "mTLS",
                "data_class": "PHI / Medical Records",
            },
        ],
        "existing_controls": [
            {
                "control_family": "IAM_MFA",
                "maturity": 2,
                "description": "MFA for hospital staff VPN",
                "asset_ids": ["HC-ERP"],
            }
        ],
    }


def test_health_reports_live_stages_and_sqlite(isolated_db: Path) -> None:
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["stage_mode"] == "live-stages-1-to-4"
    assert body["storage"] == "sqlite"


def test_live_stages_1_to_4_and_exports_on_webapp_cloud(isolated_db: Path) -> None:
    client = TestClient(app)
    created = client.post(
        "/api/v1/assessments",
        content=WEBAPP_YAML_PATH.read_bytes(),
        headers={"Content-Type": "application/x-yaml"},
    )
    assert created.status_code == 201
    assessment = AssessmentResponse.model_validate(created.json())

    assert len(assessment.risk_evaluation) >= 6
    assert assessment.summary.critical_count >= 1
    assert len(assessment.rtp) == len(assessment.risk_evaluation)
    assert len(assessment.audit_cards) == assessment.summary.above_appetite_count
    assert assessment.summary.post_treatment_above_appetite_count == 0

    pdf_resp = client.get(f"/api/v1/assessments/{assessment.assessment_id}/export/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.content[:5] == b"%PDF-"

    xlsx_resp = client.get(f"/api/v1/assessments/{assessment.assessment_id}/export/xlsx")
    assert xlsx_resp.status_code == 200
    ws = load_workbook(io.BytesIO(xlsx_resp.content))["Risk_Eval"]
    assert ws.max_row == len(assessment.risk_evaluation) + 1


def test_sqlite_persistence_survives_fresh_store_instance(isolated_db: Path) -> None:
    client = TestClient(app)
    created = client.post(
        "/api/v1/assessments",
        content=WEBAPP_YAML_PATH.read_bytes(),
        headers={"Content-Type": "application/x-yaml"},
    )
    assert created.status_code == 201
    posted = AssessmentResponse.model_validate(created.json())

    # Simulate process restart by instantiating a brand-new AssessmentStore on the same file.
    reopened_store = AssessmentStore(isolated_db)
    persisted = reopened_store.get(posted.assessment_id)
    assert persisted is not None
    assert persisted == posted

    persisted_input = reopened_store.get_input(posted.assessment_id)
    assert persisted_input is not None
    assert persisted_input.organization_context.name == "Hybrid SaaS & Billing Platform"

    summary_ids = [row["assessment_id"] for row in reopened_store.list_summaries()]
    assert posted.assessment_id in summary_ids
    assert "ASM-MOCK-001" in summary_ids


def test_api_determinism_identical_inputs_yield_identical_outputs(isolated_db: Path) -> None:
    client = TestClient(app)
    yaml_bytes = WEBAPP_YAML_PATH.read_bytes()

    first = AssessmentResponse.model_validate(
        client.post(
            "/api/v1/assessments",
            content=yaml_bytes,
            headers={"Content-Type": "application/x-yaml"},
        ).json()
    )
    second = AssessmentResponse.model_validate(
        client.post(
            "/api/v1/assessments",
            content=yaml_bytes,
            headers={"Content-Type": "application/x-yaml"},
        ).json()
    )

    assert first.assessment_id != second.assessment_id
    assert first.summary == second.summary
    assert first.system_graph == second.system_graph
    assert first.risk_evaluation == second.risk_evaluation
    assert first.heatmap == second.heatmap
    assert first.rtp == second.rtp
    assert first.audit_cards == second.audit_cards


def test_live_pipeline_generalizes_across_distinct_architectures(isolated_db: Path) -> None:
    client = TestClient(app)

    cloud = AssessmentResponse.model_validate(
        client.post(
            "/api/v1/assessments",
            content=WEBAPP_YAML_PATH.read_bytes(),
            headers={"Content-Type": "application/x-yaml"},
        ).json()
    )
    hospital = AssessmentResponse.model_validate(
        client.post("/api/v1/assessments", json=_healthcare_json_payload()).json()
    )

    cloud_assets = {aid for r in cloud.risk_evaluation for aid in r.target_asset_ids}
    hospital_assets = {aid for r in hospital.risk_evaluation for aid in r.target_asset_ids}

    assert cloud.organization_context.sector != hospital.organization_context.sector
    assert cloud_assets.isdisjoint(hospital_assets)
    assert "HC-PORTAL" in hospital_assets or "HC-ERP" in hospital_assets
    assert cloud.risk_evaluation != hospital.risk_evaluation


def test_delete_assessment_removes_record_and_returns_404_afterward(
    isolated_db: Path,
) -> None:
    client = TestClient(app)
    created = client.post("/api/v1/assessments", json=_healthcare_json_payload())
    assert created.status_code == 201
    assessment_id = created.json()["assessment_id"]

    deleted = client.delete(f"/api/v1/assessments/{assessment_id}")
    assert deleted.status_code == 204

    assert client.get(f"/api/v1/assessments/{assessment_id}").status_code == 404
    assert client.delete(f"/api/v1/assessments/{assessment_id}").status_code == 404
