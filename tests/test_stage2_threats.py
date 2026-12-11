"""Unit tests for the threat Knowledge Base, Stage 2 matcher, and Web/Cloud profile."""

from __future__ import annotations

from pathlib import Path

import yaml

from backend.contracts.domain.graph.models.graph import CanonicalSystemGraph
from backend.contracts.common.models.family import ControlFamily
from backend.contracts.domain.graph.models.edge import GraphEdge
from backend.contracts.domain.graph.models.node import GraphNode
from backend.contracts.domain.system.models.input import InformationSystemInput
from backend.pipeline.stage1_ingest import ingest
from backend.pipeline.stage2_threats import (
    REPO_ROOT,
    load_mapping_rules,
    load_threats,
    match_threats,
    resolve_control_maturity,
)
from backend.pipeline.stage3_risk import score_matched_scenarios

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

    threat_families = {threat.control_family for threat in threats.values()}
    expected_standard = {member.value for member in ControlFamily}
    assert expected_standard.issubset(threat_families), (
        f"threats.yaml missing standard ControlFamily coverage: {expected_standard - threat_families}"
    )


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
    # Same-zone internal flows (AST-WS -> AST-ERP -> AST-PACS) must not falsely trigger cross-zone THR-17
    assert not any(m.threat_id == "THR-17" for m in hc_matches)

    fintech_payload = {
        "organization_context": {
            "name": "Atlas Open Banking & Payments",
            "sector": "FinTech",
            "compliance_targets": ["ISO27001", "PCI-DSS", "GDPR"],
            "risk_appetite_threshold": 6,
        },
        "business_processes": [
            {"id": "PRC-01", "name": "Instant Payments & Settlement", "criticality": 4, "rto_hours": 1}
        ],
        "assets": [
            {
                "id": "AST-API",
                "name": "Open Banking Payment API",
                "type": "web_api",
                "exposure": "internet",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "Kong / FastAPI",
                "trust_zone": "dmz",
            },
            {
                "id": "AST-SWIFT",
                "name": "SWIFT Settlement Gateway",
                "type": "swift_gateway_2",
                "exposure": "partner_vpn",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "SWIFT Alliance / HSM",
                "trust_zone": "partner",
            },
            {
                "id": "AST-IAM",
                "name": "OAuth2 FAPI Identity Provider",
                "type": "iam",
                "exposure": "internet",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "Keycloak / OIDC",
                "trust_zone": "dmz",
            },
            {
                "id": "AST-LEDGER",
                "name": "Core Transaction Ledger DB",
                "type": "database",
                "exposure": "internal",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "PostgreSQL Citus",
                "trust_zone": "internal",
            },
            {
                "id": "AST-KYC",
                "name": "KYC Documents Object Bucket",
                "type": "cloud_storage",
                "exposure": "internal",
                "cia_req": {"C": 4, "I": 3, "A": 2},
                "tech_stack": "AWS S3",
                "trust_zone": "internal",
            },
            {
                "id": "AST-BKP",
                "name": "Immutable Ledger Backup Vault",
                "type": "backup_storage",
                "exposure": "air_gapped",
                "cia_req": {"C": 3, "I": 4, "A": 4},
                "tech_stack": "S3 Object Lock",
                "trust_zone": "restricted",
            },
            {
                "id": "AST-CICD",
                "name": "FinTech Release Pipeline",
                "type": "cicd",
                "exposure": "partner_vpn",
                "cia_req": {"C": 3, "I": 4, "A": 2},
                "tech_stack": "GitHub Actions",
                "trust_zone": "partner",
            },
        ],
        "data_flows": [
            {
                "src": "Partner_Banks",
                "dst": "AST-API",
                "protocol": "HTTPS",
                "auth": "API Key",
                "data_class": "PCI / Payment",
            },
            {
                "src": "AST-API",
                "dst": "AST-LEDGER",
                "protocol": "HTTPS",
                "auth": "mTLS",
                "data_class": "Transaction / IBAN",
            },
            {
                "src": "AST-API",
                "dst": "AST-KYC",
                "protocol": "HTTPS",
                "auth": "IAM Role",
                "data_class": "KYC / PII",
            },
            {
                "src": "AST-SWIFT",
                "dst": "AST-LEDGER",
                "protocol": "HTTPS",
                "auth": "mTLS",
                "data_class": "SWIFT Settlement",
            },
        ],
        "existing_controls": [
            {"control_family": "WAF_API", "maturity": 2, "asset_ids": ["AST-API"]},
            {"control_family": "IAM_MFA", "maturity": 3, "asset_ids": ["AST-IAM"]},
            {"control_family": "ENCRYPTION", "maturity": 3},
            {"control_family": "NETWORK_SEGMENTATION", "maturity": 3, "asset_ids": ["AST-BKP"]},
        ],
    }
    ft_input, ft_graph = ingest(fintech_payload)
    ft_matches = match_threats(ft_input, system_graph=ft_graph)
    ft_threats = {m.threat_id for m in ft_matches}

    assert {
        "THR-01",
        "THR-02",
        "THR-04",
        "THR-05",
        "THR-06",
        "THR-07",
        "THR-08",
        "THR-09",
        "THR-11",
        "THR-14",
        "THR-16",
        "THR-17",
        "THR-18",
    }.issubset(ft_threats)
    # Air-gapped backup vault should not falsely trigger online lateral ransomware THR-03
    assert not any(m.threat_id == "THR-03" and m.target_asset_ids == ["AST-BKP"] for m in ft_matches)
    # Payment/webhook spoofing THR-18 targets custom swift_gateway_2 asset
    assert any(m.threat_id == "THR-18" and m.target_asset_ids == ["AST-SWIFT"] for m in ft_matches)
    # Cross-zone unsegmented ledger triggers THR-17, while segmented AST-BKP (maturity=3) does not
    assert any(m.threat_id == "THR-17" and m.target_asset_ids == ["AST-LEDGER"] for m in ft_matches)
    assert not any(m.threat_id == "THR-17" and m.target_asset_ids == ["AST-BKP"] for m in ft_matches)

    # End-to-end Stage 1 -> Stage 2 -> Stage 3 scoring succeeds across Healthcare and FinTech profiles
    for profile_input, profile_graph in ((hc_input, ingest(hc_input)[1]), (ft_input, ft_graph)):
        matched = match_threats(profile_input, system_graph=profile_graph)
        risks, heatmap, summary = score_matched_scenarios(profile_input, matched)
        assert len(risks) == len(matched)
        assert summary.total_risks == len(risks)
        assert sum(cell.count for cell in heatmap.cells) == len(risks)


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
