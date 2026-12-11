"""Stage 3: Deterministic ISO 27005 / EBIOS RM Risk Scoring Engine for AuditFlow GRC."""

from __future__ import annotations

from collections import defaultdict
from typing import Sequence

from backend.contracts.domain.risk.models.summary import AssessmentSummary
from backend.contracts.domain.system.models.asset import Asset
from backend.contracts.domain.system.models.cia import CIARequirement
from backend.contracts.common.models.exposure import ExposureLevel
from backend.contracts.domain.risk.models.cell import HeatmapCell
from backend.contracts.domain.risk.models.heatmap import HeatmapMatrix
from backend.contracts.domain.system.models.input import InformationSystemInput
from backend.contracts.domain.risk.models.risk import RiskItem
from backend.contracts.common.models.rating import RiskRating
from backend.contracts.common.rating import score_to_rating
from backend.contracts.modules.matching.models.scenario import MatchedThreatScenario

EXPOSURE_TO_BASE_LIKELIHOOD: dict[ExposureLevel, int] = {
    ExposureLevel.INTERNET: 4,
    ExposureLevel.PARTNER_VPN: 3,
    ExposureLevel.INTERNAL: 2,
    ExposureLevel.AIR_GAPPED: 1,
}

_VALID_CIA_DIMENSIONS: frozenset[str] = frozenset({"C", "I", "A"})


def clamp_scale(value: int, low: int = 1, high: int = 4) -> int:
    """Clamp an integer score onto the bounded GRC scale [low, high]."""
    return max(low, min(high, value))


def compute_base_likelihood(assets: Sequence[Asset]) -> int:
    """Compute base likelihood (1..4) from the maximum target asset exposure."""
    if not assets:
        raise ValueError("At least one target asset is required to compute base likelihood.")
    return max(EXPOSURE_TO_BASE_LIKELIHOOD[asset.exposure] for asset in assets)


def compute_dampened_likelihood(base_likelihood: int, control_maturity: int) -> int:
    """Apply Stage 3 maturity dampening: clamp(L_base - floor(maturity / 2), 1, 4)."""
    if not 1 <= base_likelihood <= 4:
        raise ValueError(f"base_likelihood must be between 1 and 4, got {base_likelihood}.")
    if not 0 <= control_maturity <= 4:
        raise ValueError(f"control_maturity must be between 0 and 4, got {control_maturity}.")
    return clamp_scale(base_likelihood - (control_maturity // 2), 1, 4)


def compute_cia_impact(
    assets: Sequence[Asset],
    affected_cia: Sequence[str],
) -> tuple[CIARequirement, int]:
    """Compute compromised CIA impact vector and overall impact (1..4).

    Unaffected dimensions default to baseline 1 so RiskItem.impact == max(C, I, A)
    always holds even when a threat only compromises lower-scoring dimensions.
    """
    if not assets:
        raise ValueError("At least one target asset is required to compute CIA impact.")
    if not affected_cia:
        raise ValueError("affected_cia must specify at least one CIA dimension.")

    invalid_dims = [dim for dim in affected_cia if dim not in _VALID_CIA_DIMENSIONS]
    if invalid_dims:
        raise ValueError(
            f"Invalid CIA dimension(s): {', '.join(invalid_dims)}. Expected subset of C, I, A."
        )

    affected_set = set(affected_cia)
    cia_values = {
        dim: (max(getattr(asset.cia_req, dim) for asset in assets) if dim in affected_set else 1)
        for dim in ("C", "I", "A")
    }
    cia_impact = CIARequirement(C=cia_values["C"], I=cia_values["I"], A=cia_values["A"])
    return cia_impact, cia_impact.max_impact


def resolve_control_context(
    is_input: InformationSystemInput,
    control_family: str,
    asset_ids: Sequence[str],
) -> tuple[int, str]:
    """Resolve conservative control maturity (0..4) and summary for a control family.

    Follows Day-1 decisions: asset-scoped controls take priority over org-wide
    controls (`asset_ids == []`); if multiple match, min(maturity) governs.
    """
    target_set = set(asset_ids)
    asset_scoped = [
        ctl
        for ctl in is_input.existing_controls
        if ctl.control_family == control_family and ctl.asset_ids and (set(ctl.asset_ids) & target_set)
    ]
    matching = asset_scoped or [
        ctl
        for ctl in is_input.existing_controls
        if ctl.control_family == control_family and not ctl.asset_ids
    ]

    if not matching:
        return 0, f"No documented {control_family} control (Maturity: 0)"

    maturity = min(ctl.maturity for ctl in matching)
    descriptions = sorted({ctl.description.strip() for ctl in matching if ctl.description.strip()})
    summary_text = "; ".join(descriptions) if descriptions else f"{control_family} control"
    return maturity, f"{summary_text} (Maturity: {maturity})"


def build_heatmap(risks: Sequence[RiskItem]) -> HeatmapMatrix:
    """Build the complete 4x4 HeatmapMatrix containing all 16 (L, I) cells."""
    risks_by_coord: dict[tuple[int, int], list[str]] = defaultdict(list)
    for risk in risks:
        risks_by_coord[(risk.likelihood, risk.impact)].append(risk.risk_id)

    cells: list[HeatmapCell] = []
    for likelihood in range(1, 5):
        for impact in range(1, 5):
            score = likelihood * impact
            risk_ids = sorted(risks_by_coord[(likelihood, impact)])
            cells.append(
                HeatmapCell(
                    likelihood=likelihood,
                    impact=impact,
                    score=score,
                    rating=score_to_rating(score),
                    count=len(risk_ids),
                    risk_ids=risk_ids,
                )
            )
    return HeatmapMatrix(cells=cells)


def build_summary(
    risks: Sequence[RiskItem],
    risk_appetite_threshold: int = 6,
    post_treatment_above_appetite_count: int = 0,
) -> AssessmentSummary:
    """Derive deterministic executive summary counts from evaluated risks."""
    return AssessmentSummary(
        total_risks=len(risks),
        critical_count=sum(1 for r in risks if r.rating == RiskRating.CRITICAL),
        high_count=sum(1 for r in risks if r.rating == RiskRating.HIGH),
        medium_count=sum(1 for r in risks if r.rating == RiskRating.MEDIUM),
        low_count=sum(1 for r in risks if r.rating == RiskRating.LOW),
        above_appetite_count=sum(1 for r in risks if r.score >= risk_appetite_threshold),
        post_treatment_above_appetite_count=post_treatment_above_appetite_count,
    )


def score_matched_scenarios(
    is_input: InformationSystemInput,
    scenarios: Sequence[MatchedThreatScenario],
) -> tuple[list[RiskItem], HeatmapMatrix, AssessmentSummary]:
    """Deterministically score Stage 2 threat scenarios into RiskItems, heatmap, and summary."""
    asset_by_id = {asset.id: asset for asset in is_input.assets}
    threshold = is_input.organization_context.risk_appetite_threshold

    scored_entries: list[tuple[tuple[int, int, int, str, tuple[str, ...]], dict[str, object]]] = []
    for scenario in scenarios:
        target_assets: list[Asset] = []
        for asset_id in scenario.target_asset_ids:
            if asset_id not in asset_by_id:
                raise ValueError(
                    f"Scenario '{scenario.threat_id}' references unknown asset_id '{asset_id}'."
                )
            target_assets.append(asset_by_id[asset_id])

        cia_impact, impact = compute_cia_impact(target_assets, scenario.affected_cia)
        base_likelihood = compute_base_likelihood(target_assets)
        control_maturity, existing_control_summary = resolve_control_context(
            is_input, scenario.control_family, scenario.target_asset_ids
        )
        likelihood = compute_dampened_likelihood(base_likelihood, control_maturity)
        score = likelihood * impact
        rating = score_to_rating(score)
        exceeds_appetite = score >= threshold

        sort_key = (
            -score,
            -impact,
            -likelihood,
            scenario.threat_id,
            tuple(sorted(scenario.target_asset_ids)),
        )
        scored_entries.append(
            (
                sort_key,
                {
                    "layer": scenario.layer,
                    "target_asset_ids": list(scenario.target_asset_ids),
                    "target_asset_label": scenario.target_asset_label,
                    "threat_id": scenario.threat_id,
                    "threat_title": scenario.threat_title,
                    "scenario_description": scenario.scenario_description,
                    "taxonomy_refs": list(scenario.taxonomy_refs),
                    "control_family": scenario.control_family,
                    "existing_control_summary": existing_control_summary,
                    "control_maturity": control_maturity,
                    "cia_impact": cia_impact,
                    "impact": impact,
                    "base_likelihood": base_likelihood,
                    "likelihood": likelihood,
                    "score": score,
                    "rating": rating,
                    "exceeds_appetite": exceeds_appetite,
                },
            )
        )

    scored_entries.sort(key=lambda item: item[0])

    risks = [
        RiskItem(risk_id=f"RSK-{idx:02d}", **payload)
        for idx, (_, payload) in enumerate(scored_entries, start=1)
    ]
    heatmap = build_heatmap(risks)
    summary = build_summary(risks, risk_appetite_threshold=threshold)
    return risks, heatmap, summary


def evaluate_risks(
    is_input: InformationSystemInput,
    scenarios: Sequence[MatchedThreatScenario],
) -> list[RiskItem]:
    """Convenience wrapper returning only the deterministically ordered RiskItem list."""
    risks, _, _ = score_matched_scenarios(is_input, scenarios)
    return risks
