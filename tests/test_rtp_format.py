"""Day-1 validation tests for RTP, Control Audit Card format, and controls KB."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from backend.contracts.domain.treatment.models.card import ControlAuditCard
from backend.contracts.common.models.priority import PriorityLevel
from backend.contracts.domain.treatment.models.item import RTPItem
from backend.contracts.common.models.decision import TreatmentDecision

REPO_ROOT = Path(__file__).resolve().parents[1]
MOCK_RTP_PATH = REPO_ROOT / "examples" / "mock_rtp_example.json"
CONTROLS_KB_PATH = REPO_ROOT / "knowledge_base" / "controls.yaml"


def test_mock_rtp_example_matches_pydantic_contract() -> None:
    payload = json.loads(MOCK_RTP_PATH.read_text(encoding="utf-8"))

    rtp_items = [RTPItem.model_validate(item) for item in payload["rtp"]]
    audit_cards = [ControlAuditCard.model_validate(card) for card in payload["audit_cards"]]

    assert len(rtp_items) == 5
    assert len(audit_cards) == 4

    decisions = {item.decision for item in rtp_items}
    priorities = {item.priority for item in rtp_items}
    assert TreatmentDecision.MITIGATE in decisions
    assert TreatmentDecision.MITIGATE_TRANSFER in decisions
    assert TreatmentDecision.ACCEPT in decisions
    assert {PriorityLevel.P0, PriorityLevel.P1, PriorityLevel.P2, PriorityLevel.NONE} <= priorities

    for item in rtp_items:
        if item.decision != TreatmentDecision.ACCEPT and item.residual_score == 4:
            assert item.requires_ciso_signoff is True
        else:
            assert item.requires_ciso_signoff is False

    rtp_risk_ids = {item.risk_id for item in rtp_items}
    for card in audit_cards:
        assert card.risk_id in rtp_risk_ids
        assert card.narrative_enriched is False


def test_controls_yaml_has_required_stage4_fields() -> None:
    kb = yaml.safe_load(CONTROLS_KB_PATH.read_text(encoding="utf-8"))
    controls = kb["controls"]

    families = {c["control_family"] for c in controls}
    expected = {
        "WAF_API",
        "IAM_MFA",
        "BACKUP_IMMUTABLE",
        "ENCRYPTION",
        "SDLC_CI",
        "LOGGING_SIEM",
    }
    assert expected <= families

    for ctrl in controls:
        assert ctrl["target_maturity"] >= 3
        assert ctrl["owner_role"]
        assert ctrl["implementation_actions"]
        assert len(ctrl["iso_27001_controls"]) >= 1
        assert len(ctrl["cis_v8_controls"]) >= 1
        assert len(ctrl["engineering_steps"]) >= 1
        assert len(ctrl["verification_checklist"]) >= 1
        assert len(ctrl["kpis_kris"]) >= 1
