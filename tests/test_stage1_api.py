"""Tests for Stage 1 ingestion, canonical system graph, and Day-2 FastAPI endpoints."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pydantic import ValidationError

from backend.main import (
    app,
    configure_store,
)
from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.contracts.common.models.exposure import ExposureLevel
from backend.pipeline.stage1_ingest import (
    IngestionError,
    build_system_graph,
    ingest,
    parse_raw_input,
)
from backend.pipeline.stage2_threats import match_threats

REPO_ROOT = Path(__file__).resolve().parents[1]
WEBAPP_YAML_PATH = REPO_ROOT / "examples" / "is_webapp_cloud.yaml"


@pytest.fixture(autouse=True)
def _clean_api_store(tmp_path: Path) -> None:
    """Use an isolated temporary SQLite database before each test."""
    configure_store(tmp_path / "test_stage1_api.db", seed_mock=True)


def _sample_json_payload(threshold: int = 6) -> dict:
    """Return a minimal valid canonical IS payload for API tests."""
    return {
        "organization_context": {
            "name": "Acme FinTech",
            "sector": "FinTech",
            "compliance_targets": ["ISO27001", "PCI-DSS"],
            "risk_appetite_threshold": threshold,
        },
        "business_processes": [
            {
                "id": "PRC-01",
                "name": "Payment Processing",
                "criticality": 4,
                "rto_hours": 2,
            }
        ],
        "assets": [
            {
                "id": "AST-01",
                "name": "Payments API",
                "type": "web_api",
                "exposure": "internet",
                "cia_req": {"C": 4, "I": 4, "A": 3},
                "tech_stack": "FastAPI",
            },
            {
                "id": "AST-02",
                "name": "Core Ledger DB",
                "type": "database",
                "exposure": "internal",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "PostgreSQL",
            },
        ],
        "data_flows": [
            {
                "src": "Internet_Users",
                "dst": "AST-01",
                "protocol": "HTTPS",
                "auth": "JWT",
                "data_class": "Financial",
            },
            {
                "src": "AST-01",
                "dst": "AST-02",
                "protocol": "TLS/SQL",
                "auth": "mTLS",
                "data_class": "Financial",
            },
        ],
        "existing_controls": [
            {"control_family": "WAF_API", "maturity": 1, "asset_ids": ["AST-01"]}
        ],
    }


# ---------------------------------------------------------------------------
# Stage 1 Ingestion & Graph Tests
# ---------------------------------------------------------------------------


def test_stage1_ingests_webapp_cloud_yaml_and_builds_graph() -> None:
    is_input, graph = ingest(WEBAPP_YAML_PATH)

    assert is_input.organization_context.name == "Hybrid SaaS & Billing Platform"
    assert len(graph.nodes) == 7  # 6 assets + Internet_Users external actor
    assert len(graph.edges) == 6

    node_by_id = {node.id: node for node in graph.nodes}
    assert node_by_id["Internet_Users"].kind == "external_actor"
    assert node_by_id["Internet_Users"].trust_zone == "external"
    assert node_by_id["AST-01"].trust_zone == "dmz"
    assert node_by_id["AST-01"].cia_max == 4

    assert list(graph.trust_zones.keys()) == ["external", "dmz", "partner", "internal"]
    assert graph.trust_zones["external"] == ["Internet_Users"]
    assert graph.trust_zones["dmz"] == ["AST-01", "AST-02"]

    edge_map = {(e.src, e.dst): e for e in graph.edges}
    assert edge_map[("Internet_Users", "AST-01")].crosses_trust_boundary is True
    assert edge_map[("AST-05", "AST-03")].crosses_trust_boundary is False


def test_stage1_assigns_default_trust_zones_from_exposure() -> None:
    payload = {
        "organization_context": {"sector": "Healthcare", "risk_appetite_threshold": 6},
        "business_processes": [
            {"id": "PRC-01", "name": "Care", "criticality": 4, "rto_hours": 4}
        ],
        "assets": [
            {
                "id": "A1",
                "type": "web_api",
                "exposure": "internet",
                "cia_req": {"C": 3, "I": 3, "A": 2},
                "tech_stack": "REST",
            },
            {
                "id": "A2",
                "type": "app_server",
                "exposure": "partner_vpn",
                "cia_req": {"C": 3, "I": 3, "A": 2},
                "tech_stack": "Linux",
            },
            {
                "id": "A3",
                "type": "database",
                "exposure": "internal",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "Postgres",
            },
            {
                "id": "A4",
                "type": "backup_storage",
                "exposure": "restricted",
                "cia_req": {"C": 3, "I": 4, "A": 4},
                "tech_stack": "WORM Tape",
            },
        ],
    }

    is_input, graph = ingest(payload)
    zone_by_id = {n.id: n.trust_zone for n in graph.nodes}
    assert is_input.assets[3].exposure == ExposureLevel.AIR_GAPPED
    assert zone_by_id == {
        "A1": "dmz",
        "A2": "partner",
        "A3": "internal",
        "A4": "restricted",
    }


def test_stage1_output_feeds_stage2_threat_matcher_deterministically() -> None:
    is_input, graph = ingest(WEBAPP_YAML_PATH)
    first_run = match_threats(is_input, graph)
    second_run = match_threats(is_input, build_system_graph(is_input))

    assert len(first_run) >= 6
    assert first_run == second_run


@pytest.mark.parametrize(
    "bad_raw,content_type",
    [
        ("", "application/json"),
        ("   \n  ", "application/x-yaml"),
        ("invalid: [unclosed", "application/x-yaml"),
        ('{"broken": ', "application/json"),
        ("- just\n- a\n- list", "application/x-yaml"),
    ],
)
def test_stage1_rejects_malformed_or_non_mapping_raw_inputs(
    bad_raw: str,
    content_type: str,
) -> None:
    with pytest.raises(IngestionError):
        parse_raw_input(bad_raw, content_type=content_type)


def test_stage1_rejects_invalid_schema_values() -> None:
    bad = _sample_json_payload()
    bad["assets"][0]["cia_req"]["C"] = 9
    with pytest.raises(ValidationError):
        ingest(bad)


# ---------------------------------------------------------------------------
# Day-2 FastAPI Endpoints & Export Tests
# ---------------------------------------------------------------------------


def test_health_and_preseeded_list() -> None:
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    listing = client.get("/api/v1/assessments")
    assert listing.status_code == 200
    ids = [item["assessment_id"] for item in listing.json()]
    assert "ASM-MOCK-001" in ids


def test_post_json_and_get_assessment_roundtrip() -> None:
    client = TestClient(app)
    payload = _sample_json_payload(threshold=9)

    created = client.post("/api/v1/assessments", json=payload)
    assert created.status_code == 201
    data = AssessmentResponse.model_validate(created.json())

    assert data.organization_context.name == "Acme FinTech"
    assert len(data.risk_evaluation) >= 2
    assert all(
        aid in {"AST-01", "AST-02"}
        for risk in data.risk_evaluation
        for aid in risk.target_asset_ids
    )
    assert data.summary.above_appetite_count == sum(
        1 for r in data.risk_evaluation if r.score >= 9
    )
    assert len(data.rtp) == len(data.risk_evaluation)
    assert len(data.audit_cards) == data.summary.above_appetite_count
    assert data.summary.post_treatment_above_appetite_count == sum(
        1 for item in data.rtp if item.residual_score >= 9
    )
    assert len(data.system_graph.nodes) == 3  # Internet_Users + AST-01 + AST-02

    fetched = client.get(f"/api/v1/assessments/{data.assessment_id}")
    assert fetched.status_code == 200
    assert fetched.json()["assessment_id"] == data.assessment_id


def test_post_yaml_input_and_exports_work_end_to_end() -> None:
    client = TestClient(app)
    yaml_bytes = WEBAPP_YAML_PATH.read_bytes()

    created = client.post(
        "/api/v1/assessments",
        content=yaml_bytes,
        headers={"Content-Type": "application/x-yaml"},
    )
    assert created.status_code == 201
    assessment_id = created.json()["assessment_id"]
    assert len(created.json()["system_graph"]["nodes"]) == 7

    pdf_resp = client.get(f"/api/v1/assessments/{assessment_id}/export/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert f"{assessment_id}.pdf" in pdf_resp.headers["content-disposition"]
    assert pdf_resp.content[:5] == b"%PDF-"

    xlsx_resp = client.get(f"/api/v1/assessments/{assessment_id}/export/xlsx")
    assert xlsx_resp.status_code == 200
    assert (
        xlsx_resp.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert f"{assessment_id}.xlsx" in xlsx_resp.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(xlsx_resp.content))
    for tab in ("Risk_Eval", "RTP", "Control_Cards"):
        assert tab in wb.sheetnames


def test_api_validation_422_and_unknown_id_404_and_cors() -> None:
    client = TestClient(app)

    bad_yaml = client.post(
        "/api/v1/assessments",
        content=b"invalid: [",
        headers={"Content-Type": "application/x-yaml"},
    )
    assert bad_yaml.status_code == 422

    bad_bounds = _sample_json_payload()
    bad_bounds["assets"][0]["cia_req"]["C"] = 9
    assert client.post("/api/v1/assessments", json=bad_bounds).status_code == 422

    assert client.get("/api/v1/assessments/ASM-DOES-NOT-EXIST").status_code == 404
    assert client.get("/api/v1/assessments/ASM-DOES-NOT-EXIST/export/pdf").status_code == 404
    assert client.get("/api/v1/assessments/ASM-DOES-NOT-EXIST/export/xlsx").status_code == 404

    preflight = client.options(
        "/api/v1/assessments",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == "*"
