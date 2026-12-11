"""Unit tests for Stage 4 deterministic RTP & Control Audit Card generator."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from backend.exporters import (
    export_pdf_bytes,
    export_xlsx_bytes,
)
from backend.contracts.domain.assessment.models.response import AssessmentResponse
from backend.contracts.domain.system.models.cia import CIARequirement
from backend.contracts.domain.system.models.organization import OrganizationContext
from backend.contracts.common.models.priority import PriorityLevel
from backend.contracts.domain.risk.models.risk import RiskItem
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.models.decision import TreatmentDecision
from backend.fixtures.mock import load_mock_assessment
from backend.contracts.common.rating import score_to_rating
from backend.pipeline.stage1_ingest import ingest
from backend.pipeline.stage2_threats import match_threats
from backend.pipeline.stage3_risk import score_matched_scenarios
from backend.pipeline.stage4_rtp import (
    build_post_treatment_summary,
    build_rtp_and_audit_cards,
    count_post_treatment_above_appetite,
    load_controls,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
WEBAPP_YAML_PATH = REPO_ROOT / "examples" / "is_webapp_cloud.yaml"


def _short_codes(entries: list[str]) -> list[str]:
    return [entry.split(" (", 1)[0].strip() for entry in entries if entry.strip()]


def _make_risk(
    risk_id: str,
    control_family: str,
    likelihood: int,
    impact: int,
    threshold: int = 6,
    maturity: int = 1,
) -> RiskItem:
    score = likelihood * impact
    return RiskItem(
        risk_id=risk_id,
        layer="Test Layer",
        target_asset_ids=["AST-01"],
        target_asset_label="API Gateway & Backend",
        threat_id="THR-01",
        threat_title=f"Scenario for {control_family}",
        scenario_description="Synthetic scenario for Day-3 boundary testing.",
        taxonomy_refs=["OWASP A01"],
        control_family=control_family,
        existing_control_summary=f"Maturity {maturity}",
        control_maturity=maturity,
        cia_impact=CIARequirement(C=impact, I=1, A=1),
        impact=impact,
        base_likelihood=likelihood,
        likelihood=likelihood,
        score=score,
        rating=score_to_rating(score),
        exceeds_appetite=(score >= threshold),
    )


def test_stage4_runs_on_mock_risks_and_matches_reference_rtp() -> None:
    mock = load_mock_assessment()
    controls = load_controls()
    rtp_items, audit_cards = build_rtp_and_audit_cards(
        mock.risk_evaluation, mock.organization_context
    )

    assert len(rtp_items) == len(mock.risk_evaluation) == 6
    assert len(audit_cards) == 6
    assert count_post_treatment_above_appetite(rtp_items, mock.organization_context) == 0

    risk_by_id = {risk.risk_id: risk for risk in mock.risk_evaluation}
    expected_by_id = {item.risk_id: item for item in mock.rtp}
    for generated in rtp_items:
        expected = expected_by_id[generated.risk_id]
        kb_control = controls[risk_by_id[generated.risk_id].control_family]
        assert generated.decision == expected.decision
        assert generated.priority == expected.priority
        assert generated.horizon == expected.horizon
        assert generated.owner_role == expected.owner_role
        assert generated.target_maturity == expected.target_maturity
        assert generated.residual_likelihood == expected.residual_likelihood
        assert generated.residual_impact == expected.residual_impact
        assert generated.residual_score == expected.residual_score
        assert generated.residual_rating == expected.residual_rating
        assert generated.requires_ciso_signoff == expected.requires_ciso_signoff
        assert generated.iso_27001_controls == _short_codes(kb_control.iso_27001_controls)
        assert generated.cis_v8_controls == _short_codes(kb_control.cis_v8_controls)

    for card in audit_cards:
        assert card.mandatory is True
        assert card.narrative_enriched is False
        assert len(card.engineering_steps) >= 1
        assert len(card.verification_checklist) >= 1
        assert len(card.kpis_kris) >= 1


def test_stage4_accepts_below_appetite_risk_with_none_priority() -> None:
    org = OrganizationContext(sector="FinTech", risk_appetite_threshold=6)
    low_risk = RiskItem(
        risk_id="RSK-99",
        layer="Process / Ops",
        target_asset_ids=["AST-09"],
        target_asset_label="Internal Wiki",
        threat_id="THR-06",
        threat_title="Low Exposure Logging Gap",
        scenario_description="Minor internal documentation log gap.",
        taxonomy_refs=["OWASP A09"],
        control_family="LOGGING_SIEM",
        existing_control_summary="Basic local syslog",
        control_maturity=2,
        cia_impact=CIARequirement(C=1, I=3, A=1),
        impact=3,
        base_likelihood=2,
        likelihood=1,
        score=3,
        rating=RiskRating.LOW,
        exceeds_appetite=False,
    )

    rtp_items, audit_cards = build_rtp_and_audit_cards([low_risk], org)
    assert len(rtp_items) == 1
    assert rtp_items[0].decision == TreatmentDecision.ACCEPT
    assert rtp_items[0].priority == PriorityLevel.NONE
    assert rtp_items[0].residual_score == 3
    assert rtp_items[0].requires_ciso_signoff is False
    assert audit_cards == []


def test_stage4_handles_custom_control_family_gracefully() -> None:
    org = OrganizationContext(sector="SaaS", risk_appetite_threshold=6)
    custom_risk = RiskItem(
        risk_id="RSK-CUSTOM",
        layer="Network",
        target_asset_ids=["AST-10"],
        target_asset_label="Zero Trust Proxy",
        threat_id="THR-CUSTOM",
        threat_title="Proxy Bypass",
        scenario_description="Attacker bypasses unauthenticated edge proxy.",
        taxonomy_refs=["ATT&CK T1190"],
        control_family="ZERO_TRUST_PROXY",
        existing_control_summary="No edge policy",
        control_maturity=0,
        cia_impact=CIARequirement(C=4, I=3, A=2),
        impact=4,
        base_likelihood=4,
        likelihood=4,
        score=16,
        rating=RiskRating.CRITICAL,
        exceeds_appetite=True,
    )

    rtp_items, audit_cards = build_rtp_and_audit_cards([custom_risk], org)
    assert len(rtp_items) == 1
    assert rtp_items[0].priority == PriorityLevel.P0
    assert rtp_items[0].residual_score == 4
    assert rtp_items[0].requires_ciso_signoff is True
    assert len(audit_cards) == 1
    assert audit_cards[0].card_id == "CARD-01"


def test_stage4_resolves_expanded_control_families_from_kb() -> None:
    controls = load_controls()
    assert "NETWORK_SEGMENTATION" in controls
    assert "PATCH_VULN_MGMT" in controls
    assert controls["NETWORK_SEGMENTATION"].control_id == "CTL-07"
    assert controls["PATCH_VULN_MGMT"].control_id == "CTL-08"

    org = OrganizationContext(sector="Healthcare", risk_appetite_threshold=6)
    risks = [
        RiskItem(
            risk_id="RSK-NET",
            layer="Network",
            target_asset_ids=["AST-03"],
            target_asset_label="Core DB Subnet",
            threat_id="THR-08",
            threat_title="East-West Lateral Exposure",
            scenario_description="Flat internal network allows lateral access to database tier.",
            taxonomy_refs=["ATT&CK T1021"],
            control_family="NETWORK_SEGMENTATION",
            existing_control_summary="Single flat VLAN",
            control_maturity=1,
            cia_impact=CIARequirement(C=3, I=3, A=2),
            impact=3,
            base_likelihood=3,
            likelihood=3,
            score=9,
            rating=RiskRating.HIGH,
            exceeds_appetite=True,
        ),
        RiskItem(
            risk_id="RSK-PATCH",
            layer="Infra / Data",
            target_asset_ids=["AST-04"],
            target_asset_label="ERP Gateway",
            threat_id="THR-11",
            threat_title="Known Vulnerability Exploitation",
            scenario_description="Unpatched internet-facing gateway exposes critical CVE.",
            taxonomy_refs=["ATT&CK T1190"],
            control_family="PATCH_VULN_MGMT",
            existing_control_summary="Manual quarterly patching",
            control_maturity=1,
            cia_impact=CIARequirement(C=4, I=4, A=4),
            impact=4,
            base_likelihood=4,
            likelihood=4,
            score=16,
            rating=RiskRating.CRITICAL,
            exceeds_appetite=True,
        ),
    ]

    rtp_items, audit_cards = build_rtp_and_audit_cards(risks, org)
    assert len(rtp_items) == 2
    assert len(audit_cards) == 2

    net_ctrl = controls["NETWORK_SEGMENTATION"]
    patch_ctrl = controls["PATCH_VULN_MGMT"]

    assert rtp_items[0].owner_role == net_ctrl.owner_role
    assert rtp_items[0].iso_27001_controls == _short_codes(net_ctrl.iso_27001_controls)
    assert rtp_items[0].cis_v8_controls == _short_codes(net_ctrl.cis_v8_controls)
    assert audit_cards[0].title == net_ctrl.title
    assert audit_cards[0].engineering_steps == net_ctrl.engineering_steps

    assert rtp_items[1].owner_role == patch_ctrl.owner_role
    assert rtp_items[1].iso_27001_controls == _short_codes(patch_ctrl.iso_27001_controls)
    assert rtp_items[1].cis_v8_controls == _short_codes(patch_ctrl.cis_v8_controls)
    assert audit_cards[1].title == patch_ctrl.title
    assert audit_cards[1].engineering_steps == patch_ctrl.engineering_steps


def test_stage4_is_deterministic() -> None:
    mock = load_mock_assessment()
    first = build_rtp_and_audit_cards(mock.risk_evaluation, mock.organization_context)
    second = build_rtp_and_audit_cards(mock.risk_evaluation, mock.organization_context)
    assert first == second


def test_day3_stage1_to_stage4_pipeline_on_webapp_cloud() -> None:
    is_input, graph = ingest(WEBAPP_YAML_PATH)
    scenarios = match_threats(is_input, graph)
    risks, heatmap, raw_summary = score_matched_scenarios(is_input, scenarios)

    rtp_items, audit_cards = build_rtp_and_audit_cards(
        risks, is_input.organization_context
    )
    summary = build_post_treatment_summary(
        raw_summary, rtp_items, is_input.organization_context
    )

    response = AssessmentResponse(
        assessment_id="ASM-DAY3-E2E",
        created_at=datetime.now(timezone.utc),
        organization_context=is_input.organization_context,
        summary=summary,
        system_graph=graph,
        risk_evaluation=risks,
        heatmap=heatmap,
        rtp=rtp_items,
        audit_cards=audit_cards,
    )

    assert len(response.rtp) == len(response.risk_evaluation)
    assert response.summary.above_appetite_count == len(response.audit_cards)
    assert response.summary.post_treatment_above_appetite_count == 0
    assert any(item.decision == TreatmentDecision.ACCEPT for item in response.rtp)
    assert any(
        item.decision == TreatmentDecision.MITIGATE_TRANSFER for item in response.rtp
    )
    assert {PriorityLevel.P0, PriorityLevel.P1, PriorityLevel.P2, PriorityLevel.NONE} <= {
        item.priority for item in response.rtp
    }

    pdf_bytes = export_pdf_bytes(response)
    xlsx_bytes = export_xlsx_bytes(response)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(xlsx_bytes) > 0


def test_day3_appetite_threshold_boundary_5_vs_6() -> None:
    org = OrganizationContext(sector="SaaS", risk_appetite_threshold=6)
    # 5 is not reachable in 1..4 x 1..4 integer grid; test 4 (below 6) vs 6 (at threshold)
    # and custom threshold=5 with score=4 (below 5) vs score=6 (at/above 5).
    risks_default = [
        _make_risk("RSK-LOW4", "LOGGING_SIEM", likelihood=2, impact=2, threshold=6),
        _make_risk("RSK-MED6", "LOGGING_SIEM", likelihood=3, impact=2, threshold=6),
    ]
    rtp_default, cards_default = build_rtp_and_audit_cards(risks_default, org)
    assert rtp_default[0].decision == TreatmentDecision.ACCEPT
    assert rtp_default[0].priority == PriorityLevel.NONE
    assert rtp_default[1].decision == TreatmentDecision.MITIGATE
    assert rtp_default[1].priority == PriorityLevel.P2
    assert rtp_default[1].horizon == "60 days"
    assert len(cards_default) == 1
    assert cards_default[0].risk_id == "RSK-MED6"

    org_strict = OrganizationContext(sector="FinTech", risk_appetite_threshold=5)
    risks_strict = [
        _make_risk("RSK-4", "ENCRYPTION", likelihood=2, impact=2, threshold=5),
        _make_risk("RSK-6", "ENCRYPTION", likelihood=3, impact=2, threshold=5),
    ]
    rtp_strict, cards_strict = build_rtp_and_audit_cards(risks_strict, org_strict)
    assert rtp_strict[0].decision == TreatmentDecision.ACCEPT
    assert rtp_strict[1].decision == TreatmentDecision.MITIGATE
    assert len(cards_strict) == 1


def test_day3_residual_risk_and_ciso_signoff_boundaries() -> None:
    org_default = OrganizationContext(sector="Cloud", risk_appetite_threshold=6)
    risks = [
        _make_risk("RSK-CRIT-4X4", "WAF_API", likelihood=4, impact=4, threshold=6),
        _make_risk("RSK-CRIT-3X4", "IAM_MFA", likelihood=3, impact=4, threshold=6),
        _make_risk("RSK-HIGH-3X3", "SDLC_CI", likelihood=3, impact=3, threshold=6),
    ]
    rtp_items, _ = build_rtp_and_audit_cards(risks, org_default)

    assert rtp_items[0].residual_score == 4
    assert rtp_items[0].residual_rating == RiskRating.MEDIUM
    assert rtp_items[0].requires_ciso_signoff is True

    assert rtp_items[1].residual_score == 4
    assert rtp_items[1].requires_ciso_signoff is True

    assert rtp_items[2].residual_score == 3
    assert rtp_items[2].residual_rating == RiskRating.LOW
    assert rtp_items[2].requires_ciso_signoff is False

    org_tight = OrganizationContext(sector="Defense", risk_appetite_threshold=4)
    assert count_post_treatment_above_appetite(rtp_items, org_tight) == 2


def test_day3_empty_risks_list_handled_cleanly() -> None:
    org = OrganizationContext(sector="Healthcare", risk_appetite_threshold=6)
    rtp_items, audit_cards = build_rtp_and_audit_cards([], org)
    assert rtp_items == []
    assert audit_cards == []
    assert count_post_treatment_above_appetite(rtp_items, org) == 0


def test_day3_all_eight_kb_families_produce_valid_cards_and_rtp() -> None:
    org = OrganizationContext(sector="Enterprise", risk_appetite_threshold=6)
    controls = load_controls()
    assert len(controls) == 8

    risks = [
        _make_risk(f"RSK-{idx:02d}", family, likelihood=4, impact=4, threshold=6)
        for idx, family in enumerate(sorted(controls.keys()), start=1)
    ]
    rtp_items, audit_cards = build_rtp_and_audit_cards(risks, org)

    assert len(rtp_items) == 8
    assert len(audit_cards) == 8
    assert [c.card_id for c in audit_cards] == [f"CARD-{i:02d}" for i in range(1, 9)]

    for risk, item in zip(risks, rtp_items):
        if risk.control_family == "BACKUP_IMMUTABLE":
            assert item.decision == TreatmentDecision.MITIGATE_TRANSFER
            assert item.horizon == "0-21 days"
        elif risk.control_family == "IAM_MFA":
            assert item.decision == TreatmentDecision.MITIGATE
            assert item.horizon == "0-7 days"
        else:
            assert item.decision == TreatmentDecision.MITIGATE
            assert item.horizon == "0-14 days"
