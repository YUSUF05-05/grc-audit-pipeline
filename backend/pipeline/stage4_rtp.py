"""Stage 4: Deterministic Risk Treatment Plan (RTP) & Control Audit Card Generator."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from backend.models.schemas import (
    AssessmentSummary,
    ControlAuditCard,
    OrganizationContext,
    PriorityLevel,
    RiskItem,
    RiskRating,
    RTPItem,
    TreatmentDecision,
    score_to_rating,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONTROLS_PATH = REPO_ROOT / "knowledge_base" / "controls.yaml"

_P0_HORIZON_BY_FAMILY: dict[str, str] = {
    "IAM_MFA": "0-7 days",
    "BACKUP_IMMUTABLE": "0-21 days",
}
_HORIZON_BY_PRIORITY: dict[PriorityLevel, str] = {
    PriorityLevel.NONE: "Ongoing (Quarterly Review)",
    PriorityLevel.P0: "0-14 days",
    PriorityLevel.P1: "30 days",
    PriorityLevel.P2: "60 days",
}


class ControlDefinition(BaseModel):
    """Canonical control playbook entry loaded from knowledge_base/controls.yaml."""

    model_config = ConfigDict(extra="forbid")

    control_id: str = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    owner_role: str = Field(..., min_length=1)
    target_maturity: int = Field(..., ge=1, le=4)
    iso_27001_controls: list[str] = Field(..., min_length=1)
    cis_v8_controls: list[str] = Field(..., min_length=1)
    implementation_actions: str = Field(..., min_length=1)
    engineering_steps: list[str] = Field(..., min_length=1)
    verification_checklist: list[str] = Field(..., min_length=1)
    kpis_kris: list[str] = Field(..., min_length=1)


def load_controls(controls_path: Path | None = None) -> dict[str, ControlDefinition]:
    """Load and validate controls from YAML indexed by control_family."""
    path = controls_path or DEFAULT_CONTROLS_PATH
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    controls: dict[str, ControlDefinition] = {}
    for entry in payload.get("controls", []):
        ctrl = ControlDefinition.model_validate(entry)
        if ctrl.control_family in controls:
            raise ValueError(
                f"Duplicate control_family '{ctrl.control_family}' in {path}"
            )
        controls[ctrl.control_family] = ctrl
    return controls


def _short_control_codes(entries: list[str]) -> list[str]:
    """Extract compact standard IDs (e.g., 'A.8.26 (desc)' -> 'A.8.26') for RTP rows."""
    return [entry.split(" (", 1)[0].strip() for entry in entries if entry.strip()]


def _default_control_for(control_family: str) -> ControlDefinition:
    """Fallback playbook when a custom control_family is absent from controls.yaml."""
    return ControlDefinition(
        control_id=f"CTL-CUSTOM-{control_family}",
        control_family=control_family,
        title=f"Security Hardening for {control_family}",
        owner_role="Security Engineering Lead",
        target_maturity=3,
        iso_27001_controls=["A.8.9 (Configuration management)"],
        cis_v8_controls=["4.1 (Establish and Maintain a Secure Configuration Process)"],
        implementation_actions=(
            f"Implement documented, enforced controls for {control_family} to reach target maturity 3."
        ),
        engineering_steps=[
            f"Define and enforce baseline configuration standards for {control_family}.",
            "Automate policy enforcement and alerting in CI/CD or infrastructure posture checks.",
        ],
        verification_checklist=[
            f"Export configuration policy proving {control_family} controls are active and enforced.",
            "Review recent audit logs confirming compliance without exceptions.",
        ],
        kpis_kris=[
            f"100% of in-scope assets compliant with {control_family} baseline",
        ],
    )


def _determine_decision(risk: RiskItem, threshold: int) -> TreatmentDecision:
    """Select deterministic ISO 27005 treatment decision."""
    if risk.score < threshold:
        return TreatmentDecision.ACCEPT
    if risk.control_family == "BACKUP_IMMUTABLE":
        return TreatmentDecision.MITIGATE_TRANSFER
    return TreatmentDecision.MITIGATE


def _determine_priority(risk: RiskItem, threshold: int) -> PriorityLevel:
    """Map risk rating and appetite threshold to P0-P2 / NONE priority."""
    if risk.score < threshold:
        return PriorityLevel.NONE
    if risk.rating == RiskRating.CRITICAL:
        return PriorityLevel.P0
    if risk.rating == RiskRating.HIGH:
        return PriorityLevel.P1
    return PriorityLevel.P2


def _determine_horizon(priority: PriorityLevel, control_family: str) -> str:
    """Assign remediation timeline by priority and control family."""
    if priority == PriorityLevel.P0 and control_family in _P0_HORIZON_BY_FAMILY:
        return _P0_HORIZON_BY_FAMILY[control_family]
    return _HORIZON_BY_PRIORITY[priority]


def _split_target_assets(risk: RiskItem) -> list[str]:
    """Derive a clean non-empty asset label list for ControlAuditCard."""
    parts = [part.strip() for part in risk.target_asset_label.split("&") if part.strip()]
    return parts or [risk.target_asset_label]


def build_rtp_item(
    risk: RiskItem,
    organization_context: OrganizationContext,
    control: ControlDefinition,
) -> RTPItem:
    """Build a single deterministic RTPItem for an evaluated RiskItem."""
    threshold = organization_context.risk_appetite_threshold
    decision = _determine_decision(risk, threshold)
    priority = _determine_priority(risk, threshold)
    horizon = _determine_horizon(priority, risk.control_family)

    if decision == TreatmentDecision.ACCEPT:
        return RTPItem(
            risk_id=risk.risk_id,
            decision=decision,
            iso_27001_controls=[],
            cis_v8_controls=[],
            implementation_actions=(
                f"Risk score ({risk.score}) is within appetite threshold (< {threshold}); "
                "maintain existing controls and review quarterly."
            ),
            owner_role="System Owner",
            priority=priority,
            horizon=horizon,
            target_maturity=risk.control_maturity,
            residual_likelihood=risk.likelihood,
            residual_impact=risk.impact,
            residual_score=risk.score,
            residual_rating=risk.rating,
            requires_ciso_signoff=False,
        )

    target_maturity = control.target_maturity
    residual_likelihood = max(1, min(4, risk.likelihood - target_maturity))
    residual_impact = risk.impact
    residual_score = residual_likelihood * residual_impact
    residual_rating = score_to_rating(residual_score)

    return RTPItem(
        risk_id=risk.risk_id,
        decision=decision,
        iso_27001_controls=_short_control_codes(control.iso_27001_controls),
        cis_v8_controls=_short_control_codes(control.cis_v8_controls),
        implementation_actions=control.implementation_actions,
        owner_role=control.owner_role,
        priority=priority,
        horizon=horizon,
        target_maturity=target_maturity,
        residual_likelihood=residual_likelihood,
        residual_impact=residual_impact,
        residual_score=residual_score,
        residual_rating=residual_rating,
        requires_ciso_signoff=(residual_score >= 4),
    )


def build_audit_card(
    card_index: int,
    risk: RiskItem,
    priority: PriorityLevel,
    control: ControlDefinition,
) -> ControlAuditCard:
    """Build a ControlAuditCard for a treated risk."""
    return ControlAuditCard(
        card_id=f"CARD-{card_index:02d}",
        risk_id=risk.risk_id,
        title=control.title,
        priority=priority,
        mandatory=True,
        iso_27001_controls=list(control.iso_27001_controls),
        cis_v8_controls=_short_control_codes(control.cis_v8_controls),
        target_assets=_split_target_assets(risk),
        engineering_steps=list(control.engineering_steps),
        verification_checklist=list(control.verification_checklist),
        kpis_kris=list(control.kpis_kris),
        narrative_enriched=False,
    )


def build_rtp_and_audit_cards(
    risks: list[RiskItem],
    organization_context: OrganizationContext,
    controls_by_family: dict[str, ControlDefinition] | None = None,
    controls_path: Path | None = None,
) -> tuple[list[RTPItem], list[ControlAuditCard]]:
    """Generate deterministic RTP rows and Control Audit Cards for Stage 4."""
    controls = (
        controls_by_family
        if controls_by_family is not None
        else load_controls(controls_path)
    )

    rtp_items: list[RTPItem] = []
    audit_cards: list[ControlAuditCard] = []
    card_index = 1

    for risk in risks:
        control = controls.get(risk.control_family) or _default_control_for(
            risk.control_family
        )
        rtp_item = build_rtp_item(risk, organization_context, control)
        rtp_items.append(rtp_item)

        if rtp_item.decision != TreatmentDecision.ACCEPT:
            audit_cards.append(
                build_audit_card(card_index, risk, rtp_item.priority, control)
            )
            card_index += 1

    return rtp_items, audit_cards


def count_post_treatment_above_appetite(
    rtp_items: list[RTPItem],
    organization_context: OrganizationContext,
) -> int:
    """Count risks whose residual_score still meets/exceeds risk_appetite_threshold."""
    threshold = organization_context.risk_appetite_threshold
    return sum(1 for item in rtp_items if item.residual_score >= threshold)


def build_post_treatment_summary(
    summary: AssessmentSummary,
    rtp_items: list[RTPItem],
    organization_context: OrganizationContext,
) -> AssessmentSummary:
    """Return an updated AssessmentSummary with Stage 4 post-treatment appetite count."""
    return summary.model_copy(
        update={
            "post_treatment_above_appetite_count": count_post_treatment_above_appetite(
                rtp_items, organization_context
            )
        }
    )


if __name__ == "__main__":
    from backend.models.mock_data import load_mock_assessment

    mock = load_mock_assessment()
    rtp, cards = build_rtp_and_audit_cards(
        mock.risk_evaluation, mock.organization_context
    )
    print(f"Generated {len(rtp)} RTP items and {len(cards)} Control Audit Cards:")
    for item in rtp:
        print(
            f"  {item.risk_id}: {item.priority.value} | {item.decision.value} | "
            f"Residual={item.residual_score} ({item.residual_rating.value}) | "
            f"CISO signoff={item.requires_ciso_signoff}"
        )
