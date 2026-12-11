"""Unit tests for canonical IS input schemas, output invariants, and mock data."""

from __future__ import annotations

import copy
import pytest
from pydantic import ValidationError

from backend.contracts.common.version import SCHEMA_VERSION
from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.contracts.common.models.asset import AssetType
from backend.contracts.domain.system.models.cia import CIARequirement
from backend.contracts.common.models.family import ControlFamily
from backend.contracts.common.models.exposure import ExposureLevel
from backend.contracts.domain.system.models.input import InformationSystemInput
from backend.contracts.domain.risk.models.risk import RiskItem
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.domain.treatment.models.item import RTPItem
from backend.contracts.common.models.decision import TreatmentDecision
from backend.contracts.common.models.priority import PriorityLevel
from backend.fixtures.mock import load_mock_assessment


def _valid_input_payload() -> dict:
    """Return a minimal valid canonical InformationSystemInput payload."""
    return {
        "organization_context": {
            "name": "Example Health",
            "sector": "Healthcare",
            "compliance_targets": ["ISO27001", "GDPR"],
            "risk_appetite_threshold": 6,
        },
        "business_processes": [
            {
                "id": "PRC-01",
                "name": "Patient Admissions",
                "criticality": 4,
                "rto_hours": 4,
            }
        ],
        "assets": [
            {
                "id": "AST-01",
                "name": "Patient Portal API",
                "type": "web_api",
                "exposure": "internet",
                "cia_req": {"C": 4, "I": 4, "A": 3},
                "tech_stack": "FastAPI / PostgreSQL",
            },
            {
                "id": "AST-02",
                "name": "Core Hospital ERP",
                "type": "erp",
                "exposure": "internal",
                "cia_req": {"C": 4, "I": 4, "A": 4},
                "tech_stack": "SAP / Oracle DB",
            },
        ],
        "data_flows": [
            {
                "src": "Internet_Users",
                "dst": "AST-01",
                "protocol": "HTTPS",
                "auth": "JWT",
                "data_class": "PHI",
            },
            {
                "src": "AST-01",
                "dst": "AST-02",
                "protocol": "HTTPS",
                "auth": "mTLS",
                "data_class": "PHI",
            },
        ],
        "existing_controls": [
            {
                "control_family": "IAM_MFA",
                "maturity": 2,
                "asset_ids": ["AST-02"],
            }
        ],
    }


def test_valid_information_system_input_parses_cleanly() -> None:
    payload = _valid_input_payload()
    model = InformationSystemInput.model_validate(payload)

    assert model.organization_context.risk_appetite_threshold == 6
    assert model.assets[0].cia_req.max_impact == 4
    assert model.assets[0].exposure == ExposureLevel.INTERNET
    assert model.assets[1].type == AssetType.ERP.value


@pytest.mark.parametrize("raw_exposure", ["restricted", "Restricted", " air_gapped "])
def test_restricted_exposure_normalizes_to_air_gapped(raw_exposure: str) -> None:
    payload = _valid_input_payload()
    payload["assets"][1]["exposure"] = raw_exposure

    model = InformationSystemInput.model_validate(payload)
    assert model.assets[1].exposure == ExposureLevel.AIR_GAPPED


@pytest.mark.parametrize(
    "asset_type",
    [member.value for member in AssetType] + ["medical_imaging_pacs", "swift_gateway_2"],
)
def test_standard_and_custom_snake_case_asset_types_accepted(asset_type: str) -> None:
    payload = _valid_input_payload()
    payload["assets"][0]["type"] = asset_type

    model = InformationSystemInput.model_validate(payload)
    assert model.assets[0].type == asset_type


@pytest.mark.parametrize("bad_type", ["Web API", "123bad", "", "Web-Api", "UPPER_CASE"])
def test_invalid_asset_types_rejected(bad_type: str) -> None:
    payload = _valid_input_payload()
    payload["assets"][0]["type"] = bad_type

    with pytest.raises(ValidationError):
        InformationSystemInput.model_validate(payload)


@pytest.mark.parametrize(
    "family",
    [member.value for member in ControlFamily] + ["ZERO_TRUST_PROXY", "DLP_EMAIL_V2"],
)
def test_standard_and_custom_control_families_accepted(family: str) -> None:
    payload = _valid_input_payload()
    payload["existing_controls"][0]["control_family"] = family

    model = InformationSystemInput.model_validate(payload)
    assert model.existing_controls[0].control_family == family


@pytest.mark.parametrize("bad_family", ["iam_mfa", "IAM MFA", "1CONTROL", ""])
def test_invalid_control_families_rejected(bad_family: str) -> None:
    payload = _valid_input_payload()
    payload["existing_controls"][0]["control_family"] = bad_family

    with pytest.raises(ValidationError):
        InformationSystemInput.model_validate(payload)


@pytest.mark.parametrize("bad_cia", [0, 5])
def test_cia_bounds_rejected(bad_cia: int) -> None:
    payload = _valid_input_payload()
    payload["assets"][0]["cia_req"]["C"] = bad_cia

    with pytest.raises(ValidationError):
        InformationSystemInput.model_validate(payload)


@pytest.mark.parametrize("bad_maturity", [-1, 5])
def test_maturity_bounds_rejected(bad_maturity: int) -> None:
    payload = _valid_input_payload()
    payload["existing_controls"][0]["maturity"] = bad_maturity

    with pytest.raises(ValidationError):
        InformationSystemInput.model_validate(payload)


@pytest.mark.parametrize("bad_criticality", [0, 5])
def test_criticality_bounds_rejected(bad_criticality: int) -> None:
    payload = _valid_input_payload()
    payload["business_processes"][0]["criticality"] = bad_criticality

    with pytest.raises(ValidationError):
        InformationSystemInput.model_validate(payload)


@pytest.mark.parametrize("bad_threshold", [0, 17])
def test_risk_appetite_threshold_bounds_rejected(bad_threshold: int) -> None:
    payload = _valid_input_payload()
    payload["organization_context"]["risk_appetite_threshold"] = bad_threshold

    with pytest.raises(ValidationError):
        InformationSystemInput.model_validate(payload)


def test_empty_assets_or_processes_rejected() -> None:
    no_assets = _valid_input_payload()
    no_assets["assets"] = []
    with pytest.raises(ValidationError):
        InformationSystemInput.model_validate(no_assets)

    no_processes = _valid_input_payload()
    no_processes["business_processes"] = []
    with pytest.raises(ValidationError):
        InformationSystemInput.model_validate(no_processes)


def test_duplicate_asset_and_process_ids_rejected() -> None:
    dup_asset = _valid_input_payload()
    dup_asset["assets"][1]["id"] = "AST-01"
    with pytest.raises(ValidationError, match="Duplicate asset ID"):
        InformationSystemInput.model_validate(dup_asset)

    dup_proc = _valid_input_payload()
    dup_proc["business_processes"].append(copy.deepcopy(dup_proc["business_processes"][0]))
    with pytest.raises(ValidationError, match="Duplicate business_process ID"):
        InformationSystemInput.model_validate(dup_proc)


def test_self_loop_and_dangling_data_flows_rejected() -> None:
    self_loop = _valid_input_payload()
    self_loop["data_flows"] = [
        {
            "src": "AST-01",
            "dst": "AST-01",
            "protocol": "HTTPS",
            "auth": "JWT",
            "data_class": "PHI",
        }
    ]
    with pytest.raises(ValidationError, match="self-loop"):
        InformationSystemInput.model_validate(self_loop)

    dangling = _valid_input_payload()
    dangling["data_flows"] = [
        {
            "src": "Internet_Users",
            "dst": "Unknown_System",
            "protocol": "HTTPS",
            "auth": "None",
            "data_class": "Public",
        }
    ]
    with pytest.raises(ValidationError, match="declared asset"):
        InformationSystemInput.model_validate(dangling)


def test_control_with_unknown_asset_id_rejected() -> None:
    payload = _valid_input_payload()
    payload["existing_controls"][0]["asset_ids"] = ["AST-999"]

    with pytest.raises(ValidationError, match="unknown asset_ids"):
        InformationSystemInput.model_validate(payload)


def test_risk_item_invariants_enforced() -> None:
    base_kwargs = {
        "risk_id": "RSK-01",
        "layer": "Web / API",
        "target_asset_ids": ["AST-01"],
        "target_asset_label": "API",
        "threat_id": "THR-01",
        "threat_title": "IDOR",
        "scenario_description": "Attacker enumerates IDs.",
        "taxonomy_refs": ["OWASP API1"],
        "control_family": "WAF_API",
        "existing_control_summary": "Basic WAF",
        "control_maturity": 1,
        "cia_impact": CIARequirement(C=4, I=3, A=2),
        "impact": 4,
        "base_likelihood": 4,
        "likelihood": 3,
        "score": 12,
        "rating": RiskRating.CRITICAL,
        "exceeds_appetite": True,
    }

    assert RiskItem(**base_kwargs).score == 12

    wrong_score = dict(base_kwargs, score=9, rating=RiskRating.HIGH)
    with pytest.raises(ValidationError, match="likelihood \\* impact"):
        RiskItem(**wrong_score)

    wrong_rating = dict(base_kwargs, rating=RiskRating.HIGH)
    with pytest.raises(ValidationError, match="does not match score"):
        RiskItem(**wrong_rating)

    wrong_impact = dict(base_kwargs, impact=3, score=9, rating=RiskRating.HIGH)
    with pytest.raises(ValidationError, match="max\\(C, I, A\\)"):
        RiskItem(**wrong_impact)


def test_rtp_item_residual_invariants_enforced() -> None:
    base_kwargs = {
        "risk_id": "RSK-01",
        "decision": TreatmentDecision.MITIGATE,
        "iso_27001_controls": ["A.8.26"],
        "cis_v8_controls": ["16.11"],
        "implementation_actions": "Enforce object-level authorization.",
        "owner_role": "Backend Lead",
        "priority": PriorityLevel.P0,
        "horizon": "0-14 days",
        "target_maturity": 3,
        "residual_likelihood": 1,
        "residual_impact": 4,
        "residual_score": 4,
        "residual_rating": RiskRating.MEDIUM,
        "requires_ciso_signoff": True,
    }

    assert RTPItem(**base_kwargs).residual_score == 4

    with pytest.raises(ValidationError, match="residual_score"):
        RTPItem(**dict(base_kwargs, residual_score=6))

    with pytest.raises(ValidationError, match="residual_rating"):
        RTPItem(**dict(base_kwargs, residual_rating=RiskRating.LOW))


def test_assessment_response_rejects_inconsistent_summary_heatmap_or_rtp() -> None:
    mock_dict = load_mock_assessment().model_dump(mode="json")

    bad_summary = copy.deepcopy(mock_dict)
    bad_summary["summary"]["critical_count"] = 99
    with pytest.raises(ValidationError, match="AssessmentSummary.critical_count"):
        AssessmentResponse.model_validate(bad_summary)

    bad_heatmap = copy.deepcopy(mock_dict)
    bad_heatmap["heatmap"]["cells"][0]["risk_ids"] = ["RSK-01"]
    bad_heatmap["heatmap"]["cells"][0]["count"] = 1
    bad_heatmap["heatmap"]["cells"][15]["risk_ids"] = ["RSK-02"]
    bad_heatmap["heatmap"]["cells"][15]["count"] = 1
    with pytest.raises(ValidationError, match="wrong heatmap cell"):
        AssessmentResponse.model_validate(bad_heatmap)

    bad_rtp = copy.deepcopy(mock_dict)
    bad_rtp["rtp"][0]["risk_id"] = "RSK-999"
    with pytest.raises(ValidationError, match="unknown risk_id"):
        AssessmentResponse.model_validate(bad_rtp)


def test_mock_assessment_response_is_valid_and_deterministic() -> None:
    assessment = load_mock_assessment()

    assert assessment.schema_version == SCHEMA_VERSION
    assert len(assessment.risk_evaluation) == 6
    assert len(assessment.rtp) == 6
    assert len(assessment.audit_cards) == 6
    assert len(assessment.heatmap.cells) == 16
    assert sum(cell.count for cell in assessment.heatmap.cells) == 6
    assert assessment.summary.above_appetite_count == 6
    assert assessment.summary.post_treatment_above_appetite_count == 0

    round_tripped = AssessmentResponse.model_validate_json(assessment.model_dump_json())
    assert round_tripped == assessment
