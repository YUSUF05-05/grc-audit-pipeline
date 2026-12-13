"""Check the existing risk and residual score invariants."""

from app.src.common import max_impact, score_to_rating
from model.backend.risk import HeatmapMatrix, RiskItem
from model.backend.treatment import RTPItem


def validate_risk(risk: RiskItem) -> None:
    expected_impact = max_impact(risk.cia_impact)
    if risk.impact != expected_impact:
        raise ValueError(
            f"Risk '{risk.risk_id}': impact ({risk.impact}) must equal max(C, I, A) ({expected_impact})."
        )
    expected_score = risk.likelihood * risk.impact
    if risk.score != expected_score:
        raise ValueError(
            f"Risk '{risk.risk_id}': score ({risk.score}) must equal likelihood * impact ({expected_score})."
        )
    expected_rating = score_to_rating(risk.score)
    if risk.rating != expected_rating:
        raise ValueError(
            f"Risk '{risk.risk_id}': rating ({risk.rating.value}) does not match "
            f"score {risk.score} ({expected_rating.value})."
        )


def validate_residual(item: RTPItem) -> None:
    expected_score = item.residual_likelihood * item.residual_impact
    if item.residual_score != expected_score:
        raise ValueError(f"RTP '{item.risk_id}': residual_score ({item.residual_score}) != {expected_score}.")
    expected_rating = score_to_rating(item.residual_score)
    if item.residual_rating != expected_rating:
        raise ValueError(
            f"RTP '{item.risk_id}': residual_rating ({item.residual_rating.value}) != {expected_rating.value}."
        )


def validate_heatmap(heatmap: HeatmapMatrix) -> None:
    for cell in heatmap.cells:
        label = f"HeatmapCell({cell.likelihood}, {cell.impact})"
        expected_score = cell.likelihood * cell.impact
        if cell.score != expected_score:
            raise ValueError(f"{label}: score {cell.score} != {expected_score}.")
        expected_rating = score_to_rating(cell.score)
        if cell.rating != expected_rating:
            raise ValueError(f"{label}: rating {cell.rating.value} != {expected_rating.value}.")
        if cell.count != len(cell.risk_ids):
            raise ValueError(f"{label}: count {cell.count} != len(risk_ids) {len(cell.risk_ids)}.")
    coordinates = {(cell.likelihood, cell.impact) for cell in heatmap.cells}
    expected = {(likelihood, impact) for likelihood in range(1, 5) for impact in range(1, 5)}
    if coordinates != expected:
        raise ValueError(f"HeatmapMatrix must contain all 16 coordinates; missing {sorted(expected - coordinates)}.")
