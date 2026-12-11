"""Unit and Stage 2->3 integration tests for the deterministic Stage 3 risk engine."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.contracts.domain.system.models.asset import Asset
from backend.contracts.domain.system.models.cia import CIARequirement
from backend.contracts.common.models.family import ControlFamily
from backend.contracts.common.models.exposure import ExposureLevel
from backend.contracts.domain.system.models.input import InformationSystemInput
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.rating import score_to_rating
from backend.pipeline.stage1_ingest import ingest
from backend.contracts.modules.matching.models.scenario import MatchedThreatScenario
from backend.pipeline.stage2_threats import (
    match_threats,
    resolve_control_maturity,
)
from backend.pipeline.stage3_risk import (
    EXPOSURE_TO_BASE_LIKELIHOOD,
    build_heatmap,
    build_summary,
    compute_base_likelihood,
    compute_cia_impact,
    compute_dampened_likelihood,
    evaluate_risks,
    resolve_control_context,
    score_matched_scenarios,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROLS_PATH = REPO_ROOT / "knowledge_base" / "controls.yaml"
WEBAPP_PROFILE_PATH = REPO_ROOT / "examples" / "is_webapp_cloud.yaml"


def _make_asset(
    asset_id: str = "AST-01",
    *,
    asset_type: str = "web_api",
    exposure: str = "internet",
    cia: tuple[int, int, int] = (4, 4, 2),
) -> Asset:
    return Asset(
        id=asset_id,
        name=f"Asset {asset_id}",
        type=asset_type,
        exposure=exposure,
        cia_req=CIARequirement(C=cia[0], I=cia[1], A=cia[2]),
        tech_stack="FastAPI",
    )


def _make_input(
    *,
    assets: list[Asset] | None = None,
    existing_controls: list[dict] | None = None,
    threshold: int = 6,
) -> InformationSystemInput:
    return InformationSystemInput.model_validate(
        {
            "organization_context": {
                "name": "Test Org",
                "sector": "SaaS",
                "compliance_targets": ["ISO27001"],
                "risk_appetite_threshold": threshold,
            },
            "business_processes": [
                {"id": "PRC-01", "name": "Core Process", "criticality": 4, "rto_hours": 4}
            ],
            "assets": [asset.model_dump() for asset in (assets or [_make_asset()])],
            "data_flows": [],
            "existing_controls": existing_controls or [],
        }
    )


def _make_scenario(
    *,
    threat_id: str = "THR-01",
    target_asset_ids: list[str] | None = None,
    affected_cia: list[str] | None = None,
    control_family: str = "WAF_API",
    layer: str = "Web / API",
) -> MatchedThreatScenario:
    asset_ids = target_asset_ids or ["AST-01"]
    return MatchedThreatScenario(
        threat_id=threat_id,
        threat_title=f"Threat {threat_id}",
        layer=layer,
        scenario_description="Deterministic test threat scenario.",
        taxonomy_refs=["OWASP API1", "ATT&CK T1190"],
        affected_cia=affected_cia or ["C", "I"],
        control_family=control_family,
        target_asset_ids=asset_ids,
        target_asset_label=", ".join(asset_ids),
        matched_rule_id="RULE-TEST",
        match_reasons=["test=true"],
    )


def test_exposure_to_base_likelihood_and_multi_asset_max() -> None:
    expected = {
        ExposureLevel.INTERNET: 4,
        ExposureLevel.PARTNER_VPN: 3,
        ExposureLevel.INTERNAL: 2,
        ExposureLevel.AIR_GAPPED: 1,
    }
    assert EXPOSURE_TO_BASE_LIKELIHOOD == expected

    for level, l_base in expected.items():
        assert compute_base_likelihood([_make_asset(exposure=level.value)]) == l_base

    # Legacy "restricted" normalizes to air_gapped -> base likelihood 1
    legacy_asset = _make_asset("AST-LEG", exposure="restricted")
    assert legacy_asset.exposure == ExposureLevel.AIR_GAPPED
    assert compute_base_likelihood([legacy_asset]) == 1

    # Multi-asset scenarios use max exposure
    mixed = [
        _make_asset("AST-A", exposure="air_gapped"),
        _make_asset("AST-B", exposure="partner_vpn"),
        _make_asset("AST-C", exposure="internal"),
    ]
    assert compute_base_likelihood(mixed) == 3

    with pytest.raises(ValueError, match="At least one target asset"):
        compute_base_likelihood([])


def test_dampened_likelihood_matrix_and_clamping() -> None:
    expected_reduction = {0: 0, 1: 0, 2: -1, 3: -1, 4: -2}
    for l_base in range(1, 5):
        for maturity in range(0, 5):
            expected_l = max(1, min(4, l_base + expected_reduction[maturity]))
            assert compute_dampened_likelihood(l_base, maturity) == expected_l

    with pytest.raises(ValueError, match="base_likelihood"):
        compute_dampened_likelihood(0, 2)
    with pytest.raises(ValueError, match="base_likelihood"):
        compute_dampened_likelihood(5, 2)
    with pytest.raises(ValueError, match="control_maturity"):
        compute_dampened_likelihood(3, -1)
    with pytest.raises(ValueError, match="control_maturity"):
        compute_dampened_likelihood(3, 5)


def test_cia_impact_only_uses_compromised_dimensions() -> None:
    asset = _make_asset("AST-01", cia=(2, 2, 4))
    # Only Confidentiality is affected -> Availability=4 must NOT inflate impact to 4
    cia_vec, overall = compute_cia_impact([asset], ["C"])
    assert cia_vec == CIARequirement(C=2, I=1, A=1)
    assert overall == 2

    # Multi-asset scenarios take max per affected dimension independently
    a1 = _make_asset("AST-1", cia=(2, 4, 1))
    a2 = _make_asset("AST-2", cia=(3, 1, 4))
    cia_multi, overall_multi = compute_cia_impact([a1, a2], ["C", "I"])
    assert cia_multi == CIARequirement(C=3, I=4, A=1)
    assert overall_multi == 4

    with pytest.raises(ValueError, match="At least one target asset"):
        compute_cia_impact([], ["C"])
    with pytest.raises(ValueError, match="at least one CIA dimension"):
        compute_cia_impact([asset], [])
    with pytest.raises(ValueError, match="Invalid CIA dimension"):
        compute_cia_impact([asset], ["X"])


def test_control_maturity_resolution_priority_and_alignment_with_stage2() -> None:
    is_input = _make_input(
        assets=[_make_asset("AST-01"), _make_asset("AST-02")],
        existing_controls=[
            {"control_family": "WAF_API", "maturity": 4, "description": "Org WAF baseline"},
            {
                "control_family": "WAF_API",
                "maturity": 2,
                "description": "Legacy gateway missing DAST",
                "asset_ids": ["AST-01"],
            },
            {
                "control_family": "WAF_API",
                "maturity": 1,
                "description": "No rate limits",
                "asset_ids": ["AST-01"],
            },
        ],
    )

    # Asset-scoped controls override org-wide, and min() selects weakest matching control (1)
    mat_ast1, summary_ast1 = resolve_control_context(is_input, "WAF_API", ["AST-01"])
    assert mat_ast1 == 1
    assert mat_ast1 == resolve_control_maturity(is_input, "WAF_API", ["AST-01"])
    assert "Maturity: 1" in summary_ast1
    assert "Legacy gateway missing DAST" in summary_ast1
    assert "No rate limits" in summary_ast1

    # AST-02 falls back to org-wide WAF_API (4)
    mat_ast2, summary_ast2 = resolve_control_context(is_input, "WAF_API", ["AST-02"])
    assert mat_ast2 == 4
    assert mat_ast2 == resolve_control_maturity(is_input, "WAF_API", ["AST-02"])
    assert summary_ast2 == "Org WAF baseline (Maturity: 4)"

    # Missing family defaults to 0
    mat_missing, summary_missing = resolve_control_context(is_input, "IAM_MFA", ["AST-01"])
    assert mat_missing == 0
    assert mat_missing == resolve_control_maturity(is_input, "IAM_MFA", ["AST-01"])
    assert summary_missing == "No documented IAM_MFA control (Maturity: 0)"


def test_appetite_threshold_boundary_and_severity_bands() -> None:
    # Score 1..3 LOW, 4..6 MEDIUM, 8..9 HIGH, 12..16 CRITICAL
    expected_bands = {
        1: RiskRating.LOW,
        2: RiskRating.LOW,
        3: RiskRating.LOW,
        4: RiskRating.MEDIUM,
        6: RiskRating.MEDIUM,
        8: RiskRating.HIGH,
        9: RiskRating.HIGH,
        12: RiskRating.CRITICAL,
        16: RiskRating.CRITICAL,
    }
    for score, expected_rating in expected_bands.items():
        assert score_to_rating(score) == expected_rating

    # Compare score=4 (acceptable under default threshold 6) vs score=6 (exceeds threshold 6)
    # Note: score=5 cannot exist on 4x4 grid; threshold=5 accepts <=4 and treats >=6, while
    # under threshold=6: score=4 -> False, score=6 -> True; under threshold=8: score=6 -> False.
    assets = [
        _make_asset("AST-4", exposure="internal", cia=(2, 2, 1)),       # L=2, I=2 -> score=4
        _make_asset("AST-6", exposure="partner_vpn", cia=(2, 2, 1)),    # L=3, I=2 -> score=6
        _make_asset("AST-12", exposure="internet", cia=(3, 3, 1)),      # L=4, I=3 -> score=12
    ]
    scenarios = [
        _make_scenario(threat_id="THR-01", target_asset_ids=["AST-4"], affected_cia=["C"]),
        _make_scenario(threat_id="THR-02", target_asset_ids=["AST-6"], affected_cia=["C"]),
        _make_scenario(threat_id="THR-03", target_asset_ids=["AST-12"], affected_cia=["C"]),
    ]

    risks_default, _, summary_default = score_matched_scenarios(
        _make_input(assets=assets, threshold=6), scenarios
    )
    by_threat_default = {r.threat_id: r for r in risks_default}
    assert by_threat_default["THR-01"].score == 4
    assert by_threat_default["THR-01"].exceeds_appetite is False
    assert by_threat_default["THR-02"].score == 6
    assert by_threat_default["THR-02"].exceeds_appetite is True
    assert by_threat_default["THR-03"].score == 12
    assert by_threat_default["THR-03"].exceeds_appetite is True
    assert summary_default.above_appetite_count == 2

    # Custom threshold=8 treats score=6 as acceptable
    risks_custom, _, summary_custom = score_matched_scenarios(
        _make_input(assets=assets, threshold=8), scenarios
    )
    by_threat_custom = {r.threat_id: r for r in risks_custom}
    assert by_threat_custom["THR-02"].exceeds_appetite is False
    assert by_threat_custom["THR-03"].exceeds_appetite is True
    assert summary_custom.above_appetite_count == 1


def test_heatmap_and_summary_invariants() -> None:
    is_input = _make_input(
        assets=[
            _make_asset("AST-01", exposure="internet", cia=(4, 4, 2)),
            _make_asset("AST-02", exposure="partner_vpn", cia=(3, 3, 3)),
            _make_asset("AST-03", exposure="internal", cia=(1, 1, 2)),
        ]
    )
    scenarios = [
        _make_scenario(threat_id="THR-01", target_asset_ids=["AST-01"], affected_cia=["C", "I"]),
        _make_scenario(threat_id="THR-02", target_asset_ids=["AST-02"], affected_cia=["C"]),
        _make_scenario(threat_id="THR-03", target_asset_ids=["AST-03"], affected_cia=["A"]),
    ]
    _, system_graph = ingest(is_input)
    risks, heatmap, summary = score_matched_scenarios(is_input, scenarios)

    assert len(heatmap.cells) == 16
    assert sum(cell.count for cell in heatmap.cells) == len(risks)

    # Full AssessmentResponse model validation proves 1-to-1 heatmap & summary consistency
    response = AssessmentResponse(
        assessment_id="ASM-TEST-001",
        created_at=datetime.now(timezone.utc),
        organization_context=is_input.organization_context,
        summary=summary,
        system_graph=system_graph,
        risk_evaluation=risks,
        heatmap=heatmap,
        rtp=[],
        audit_cards=[],
    )
    assert response.summary.total_risks == 3
    assert build_heatmap(risks) == heatmap
    assert build_summary(risks, risk_appetite_threshold=6) == summary


def test_stage3_determinism_under_shuffled_scenario_order() -> None:
    is_input = InformationSystemInput.model_validate(
        yaml.safe_load(WEBAPP_PROFILE_PATH.read_text(encoding="utf-8"))
    )
    scenarios = match_threats(is_input)

    risks_a, heatmap_a, summary_a = score_matched_scenarios(is_input, scenarios)
    risks_b, heatmap_b, summary_b = score_matched_scenarios(is_input, list(reversed(scenarios)))

    assert [r.model_dump() for r in risks_a] == [r.model_dump() for r in risks_b]
    assert heatmap_a.model_dump() == heatmap_b.model_dump()
    assert summary_a.model_dump() == summary_b.model_dump()
    assert [r.risk_id for r in risks_a] == [f"RSK-{i:02d}" for i in range(1, len(risks_a) + 1)]
    assert [r.model_dump() for r in evaluate_risks(is_input, scenarios)] == [
        r.model_dump() for r in risks_a
    ]


def test_stage2_to_stage3_integration_on_webapp_cloud_profile() -> None:
    is_input, system_graph = ingest(WEBAPP_PROFILE_PATH.read_text(encoding="utf-8"))
    matched = match_threats(is_input, system_graph=system_graph)
    risks, heatmap, summary = score_matched_scenarios(is_input, matched)

    assert len(risks) == len(matched) >= 6
    by_key = {(r.threat_id, tuple(r.target_asset_ids)): r for r in risks}

    # Core Web/Cloud reference scenarios follow docs/scoring_rules.md deterministically
    assert by_key[("THR-01", ("AST-01",))].score == 16
    assert by_key[("THR-01", ("AST-01",))].rating == RiskRating.CRITICAL
    assert by_key[("THR-02", ("AST-02",))].score == 16
    assert by_key[("THR-02", ("AST-02",))].rating == RiskRating.CRITICAL
    assert by_key[("THR-03", ("AST-03",))].score == 12
    assert by_key[("THR-03", ("AST-03",))].rating == RiskRating.CRITICAL
    assert by_key[("THR-05", ("AST-05",))].score == 9
    assert by_key[("THR-05", ("AST-05",))].rating == RiskRating.HIGH

    # Unknown asset IDs in scenario fail loudly
    bad_scenario = _make_scenario(target_asset_ids=["AST-MISSING"])
    with pytest.raises(ValueError, match="unknown asset_id"):
        score_matched_scenarios(is_input, [bad_scenario])

    assert sum(cell.count for cell in heatmap.cells) == summary.total_risks


def test_controls_yaml_covers_all_standard_families_with_strict_schema() -> None:
    payload = yaml.safe_load(CONTROLS_PATH.read_text(encoding="utf-8"))
    controls = payload["controls"]

    required_keys = {
        "control_id",
        "control_family",
        "title",
        "owner_role",
        "target_maturity",
        "iso_27001_controls",
        "cis_v8_controls",
        "implementation_actions",
        "engineering_steps",
        "verification_checklist",
        "kpis_kris",
    }

    seen_families: list[str] = []
    for entry in controls:
        assert set(entry.keys()) == required_keys, (
            f"{entry.get('control_id')} keys must match ControlDefinition exactly"
        )
        assert entry["target_maturity"] >= 3
        for citation in [*entry["iso_27001_controls"], *entry["cis_v8_controls"]]:
            assert " (" in citation and citation.endswith(")"), (
                f"Citation '{citation}' must follow 'CODE (Official Title)' format"
            )
        seen_families.append(entry["control_family"])

    assert len(seen_families) == len(set(seen_families)), "Duplicate control_family detected"
    expected_standard = {member.value for member in ControlFamily}
    assert expected_standard.issubset(set(seen_families))
