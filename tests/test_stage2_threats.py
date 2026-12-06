"""Unit tests for the threat Knowledge Base, Stage 2 matcher, and Web/Cloud profile."""

from __future__ import annotations

from pathlib import Path

import yaml

from backend.models import CanonicalSystemGraph, GraphEdge, GraphNode, InformationSystemInput
from backend.pipeline.stage2_threats import (
    REPO_ROOT,
    load_mapping_rules,
    load_threats,
    match_threats,
    resolve_control_maturity,
)

CONTROLS_PATH = REPO_ROOT / "knowledge_base" / "controls.yaml"
WEBAPP_PROFILE_PATH = REPO_ROOT / "examples" / "is_webapp_cloud.yaml"


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_knowledge_base_has_at_least_15_threats_aligned_with_controls() -> None:
    threats = load_threats()
    rules = load_mapping_rules(threats=threats)
    controls_payload = _load_yaml(CONTROLS_PATH)
    defined_families = {ctl["control_family"] for ctl in controls_payload["controls"]}

    assert len(threats) >= 15
    assert len(rules) >= 15

    for threat_id, threat in threats.items():
        assert threat.control_family in defined_families, (
            f"{threat_id} uses control_family '{threat.control_family}' missing from controls.yaml"
        )
        assert any(
            ref.startswith("ATT&CK ") or ref.startswith("OWASP ") for ref in threat.taxonomy_refs
        ), f"{threat_id} must cite MITRE ATT&CK or OWASP taxonomy"


def test_webapp_cloud_profile_validates_and_matches_core_reference_scenarios() -> None:
    raw = _load_yaml(WEBAPP_PROFILE_PATH)
    is_input = InformationSystemInput.model_validate(raw)
    matched = match_threats(is_input)

    pairs = {(item.threat_id, tuple(item.target_asset_ids)) for item in matched}
    expected_core = {
        ("THR-01", ("AST-01",)),
        ("THR-02", ("AST-02",)),
        ("THR-03", ("AST-03",)),
        ("THR-04", ("AST-04",)),
        ("THR-05", ("AST-05",)),
        ("THR-06", ("AST-06",)),
    }
    assert expected_core.issubset(pairs)

    # HTTPS flows in is_webapp_cloud.yaml must not trigger cleartext THR-10
    assert not any(item.threat_id == "THR-10" for item in matched)
    # Standard app_server assets must not falsely match cloud_storage/cicd keyword fallbacks
    assert ("THR-04", ("AST-03",)) not in pairs
    assert ("THR-05", ("AST-06",)) not in pairs


def test_stage2_matching_is_strictly_deterministic() -> None:
    is_input = InformationSystemInput.model_validate(_load_yaml(WEBAPP_PROFILE_PATH))

    run_1 = match_threats(is_input)
    run_2 = match_threats(is_input)

    assert [m.model_dump() for m in run_1] == [m.model_dump() for m in run_2]


def test_stage2_generalizes_to_diverse_healthcare_and_fintech_architectures() -> None:
    healthcare_payload = {
        "organization_context": {
            "name": "Regional Medical Center",
            "sector": "Healthcare",
            "compliance_targets": ["ISO27001", "HIPAA"],
            "risk_appetite_threshold": 6,
        },
        "business_processes": [
            {"id": "PRC-01", "name": "Clinical Admissions", "criticality": 4, "rto_hours": 2}
        ],
        "assets": [
            {
                "id": "AST-ERP",
                "name": "Hospital Core ERP",
                "type": "erp",
                "exposure": "internal",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "SAP S/4HANA",
            },
            {
                "id": "AST-PACS",
                "name": "Medical Imaging Storage",
                "type": "medical_imaging_pacs",
                "exposure": "internal",
                "cia_req": {"C": 4, "I": 3, "A": 4},
                "tech_stack": "DICOM PACS Archive",
            },
            {
                "id": "AST-WS",
                "name": "Nurse Station Terminal",
                "type": "workstation",
                "exposure": "internal",
                "cia_req": {"C": 3, "I": 3, "A": 2},
                "tech_stack": "Windows 11",
            },
        ],
        "data_flows": [
            {
                "src": "AST-WS",
                "dst": "AST-ERP",
                "protocol": "HL7",
                "auth": "None",
                "data_class": "PHI",
            },
            {
                "src": "AST-ERP",
                "dst": "AST-PACS",
                "protocol": "DICOM",
                "auth": "Token",
                "data_class": "Medical Imaging PHI",
            },
        ],
        "existing_controls": [
            {"control_family": "LOGGING_SIEM", "maturity": 1},
        ],
    }
    hc_input = InformationSystemInput.model_validate(healthcare_payload)
    hc_matches = match_threats(hc_input)
    hc_threats = {m.threat_id for m in hc_matches}

    # Expect ERP ransomware/CVE, workstation phishing, cleartext HL7/DICOM, PACS storage, and SIEM org fallback
    assert {"THR-03", "THR-04", "THR-06", "THR-10", "THR-11", "THR-13"}.issubset(hc_threats)


def test_stage2_uses_system_graph_when_provided_and_respects_maturity_gates() -> None:
    payload = {
        "organization_context": {
            "name": "Hardened Air-Gapped Lab",
            "sector": "Defense",
            "compliance_targets": ["ISO27001"],
            "risk_appetite_threshold": 6,
        },
        "business_processes": [
            {"id": "PRC-01", "name": "Offline Analysis", "criticality": 3, "rto_hours": 12}
        ],
        "assets": [
            {
                "id": "AST-GW",
                "name": "Edge API Gateway",
                "type": "web_api",
                "exposure": "internet",
                "cia_req": {"C": 3, "I": 3, "A": 3},
                "tech_stack": "Envoy / FastAPI",
            },
            {
                "id": "AST-DB",
                "name": "Core Vault DB",
                "type": "database",
                "exposure": "internal",
                "cia_req": {"C": 3, "I": 3, "A": 3},
                "tech_stack": "PostgreSQL",
            },
        ],
        "data_flows": [
            {
                "src": "AST-GW",
                "dst": "AST-DB",
                "protocol": "HTTPS",
                "auth": "mTLS",
                "data_class": "Financial",
            }
        ],
        "existing_controls": [
            {"control_family": "LOGGING_SIEM", "maturity": 4},
            {"control_family": "LOGGING_SIEM", "maturity": 2, "asset_ids": ["AST-GW"]},
        ],
    }
    is_input = InformationSystemInput.model_validate(payload)

    # Asset-scoped maturity (2) overrides org-wide (4) on AST-GW
    assert resolve_control_maturity(is_input, "LOGGING_SIEM", ["AST-GW"]) == 2
    assert resolve_control_maturity(is_input, "LOGGING_SIEM", ["AST-DB"]) == 4

    graph = CanonicalSystemGraph(
        nodes=[
            GraphNode(
                id="AST-GW",
                label="Edge API Gateway",
                kind="asset",
                asset_type="web_api",
                trust_zone="dmz",
                exposure="internet",
                cia_max=3,
            ),
            GraphNode(
                id="AST-DB",
                label="Core Vault DB",
                kind="asset",
                asset_type="database",
                trust_zone="internal",
                exposure="internal",
                cia_max=3,
            ),
        ],
        edges=[
            GraphEdge(
                src="AST-GW",
                dst="AST-DB",
                protocol="HTTPS",
                auth="mTLS",
                data_class="Financial",
                crosses_trust_boundary=True,
            )
        ],
        trust_zones={"dmz": ["AST-GW"], "internal": ["AST-DB"]},
    )

    matches = match_threats(is_input, system_graph=graph)
    ssrf_matches = [m for m in matches if m.threat_id == "THR-08"]
    assert len(ssrf_matches) == 1
    assert any("outbound_trust_boundary_pivot->AST-DB" in r for r in ssrf_matches[0].match_reasons)
    # Org-wide LOGGING_SIEM maturity=4 on AST-DB suppresses THR-06 org fallback & THR-15
    assert not any(m.threat_id in {"THR-06", "THR-15"} for m in matches)
