"""Unit tests for Stage 4 deterministic RTP & Control Audit Card generator."""

from __future__ import annotations

from backend.models import (
    CIARequirement,
    OrganizationContext,
    PriorityLevel,
    RiskItem,
    RiskRating,
    TreatmentDecision,
    load_mock_assessment,
)
from backend.pipeline.stage4_rtp import (
    build_rtp_and_audit_cards,
    count_post_treatment_above_appetite,
)


def test_stage4_runs_on_mock_risks_and_matches_reference_rtp() -> None:
    mock = load_mock_assessment()
    rtp_items, audit_cards = build_rtp_and_audit_cards(
        mock.risk_evaluation, mock.organization_context
    )

    assert len(rtp_items) == len(mock.risk_evaluation) == 6
    assert len(audit_cards) == 6
    assert count_post_treatment_above_appetite(rtp_items, mock.organization_context) == 0

    expected_by_id = {item.risk_id: item for item in mock.rtp}
    for generated in rtp_items:
        expected = expected_by_id[generated.risk_id]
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
        assert generated.iso_27001_controls == expected.iso_27001_controls
        assert generated.cis_v8_controls == expected.cis_v8_controls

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


def test_stage4_is_deterministic() -> None:
    mock = load_mock_assessment()
    first = build_rtp_and_audit_cards(mock.risk_evaluation, mock.organization_context)
    second = build_rtp_and_audit_cards(mock.risk_evaluation, mock.organization_context)
    assert first == second
