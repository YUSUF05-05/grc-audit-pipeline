"""Validate the existing completed assessment contract."""

from model.backend.assessment import AssessmentResponse
from model.backend.risk import RiskRating

from .risk import validate_heatmap, validate_residual, validate_risk
from .validation import ensure_unique_ids


def validate_assessment(assessment: AssessmentResponse) -> None:
    for risk in assessment.risk_evaluation:
        validate_risk(risk)
    for item in assessment.rtp:
        validate_residual(item)
    validate_heatmap(assessment.heatmap)
    risk_ids = [risk.risk_id for risk in assessment.risk_evaluation]
    ensure_unique_ids(risk_ids, "risk")
    ensure_unique_ids([item.risk_id for item in assessment.rtp], "rtp")
    ensure_unique_ids([card.card_id for card in assessment.audit_cards], "audit_card")

    risk_by_id = {risk.risk_id: risk for risk in assessment.risk_evaluation}

    for item in assessment.rtp:
        if item.risk_id not in risk_by_id:
            raise ValueError(f"RTP item references unknown risk_id '{item.risk_id}'.")

    for card in assessment.audit_cards:
        if card.risk_id not in risk_by_id:
            raise ValueError(
                f"ControlAuditCard '{card.card_id}' references unknown risk_id '{card.risk_id}'."
            )

    threshold = assessment.organization_context.risk_appetite_threshold
    expected_counts = {
        "total_risks": len(assessment.risk_evaluation),
        "critical_count": sum(1 for r in assessment.risk_evaluation if r.rating == RiskRating.CRITICAL),
        "high_count": sum(1 for r in assessment.risk_evaluation if r.rating == RiskRating.HIGH),
        "medium_count": sum(1 for r in assessment.risk_evaluation if r.rating == RiskRating.MEDIUM),
        "low_count": sum(1 for r in assessment.risk_evaluation if r.rating == RiskRating.LOW),
        "above_appetite_count": sum(1 for r in assessment.risk_evaluation if r.score >= threshold),
    }
    for field_name, expected_val in expected_counts.items():
        actual_val = getattr(assessment.summary, field_name)
        if actual_val != expected_val:
            raise ValueError(
                f"AssessmentSummary.{field_name} ({actual_val}) does not match risk_evaluation ({expected_val})."
            )

    cell_map = {(cell.likelihood, cell.impact): list(cell.risk_ids) for cell in assessment.heatmap.cells}
    seen_in_heatmap: list[str] = []
    for coord, cell_risks in cell_map.items():
        for rid in cell_risks:
            if rid not in risk_by_id:
                raise ValueError(f"Heatmap cell {coord} references unknown risk_id '{rid}'.")
            risk = risk_by_id[rid]
            if (risk.likelihood, risk.impact) != coord:
                raise ValueError(
                    f"Risk '{rid}' at ({risk.likelihood}, {risk.impact}) placed in wrong heatmap cell {coord}."
                )
            seen_in_heatmap.append(rid)

    if len(seen_in_heatmap) != len(risk_ids) or set(seen_in_heatmap) != set(risk_ids):
        raise ValueError("Heatmap risk_ids must match risk_evaluation 1-to-1.")
