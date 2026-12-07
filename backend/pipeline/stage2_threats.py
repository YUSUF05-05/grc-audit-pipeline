"""Stage 2: Deterministic Threat Scenario Matcher for AuditFlow GRC."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.models.schemas import (
    Asset,
    AssetType,
    CanonicalSystemGraph,
    DataFlow,
    ExposureLevel,
    InformationSystemInput,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_THREATS_PATH = REPO_ROOT / "knowledge_base" / "threats.yaml"
DEFAULT_MAPPING_RULES_PATH = REPO_ROOT / "knowledge_base" / "mapping_rules.yaml"
STANDARD_ASSET_TYPES = frozenset(member.value for member in AssetType)

CIADimension = Literal["C", "I", "A"]
MatchMode = Literal["per_asset", "per_flow_target", "siem_or_org_fallback"]


class ThreatDefinition(BaseModel):
    """Canonical threat scenario entry loaded from knowledge_base/threats.yaml."""

    model_config = ConfigDict(extra="forbid")

    threat_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    layer: str = Field(..., min_length=1)
    scenario_description: str = Field(..., min_length=1)
    taxonomy_refs: list[str] = Field(..., min_length=1)
    affected_cia: list[CIADimension] = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)


class FlowConditions(BaseModel):
    """Optional data-flow predicates evaluated by a mapping rule."""

    model_config = ConfigDict(extra="forbid")

    weak_auth_keywords: list[str] = Field(default_factory=list)
    cleartext_protocols: list[str] = Field(default_factory=list)
    sensitive_data_keywords: list[str] = Field(default_factory=list)
    requires_outbound_internal_flow: bool = False
    requires_inbound_cross_zone_flow: bool = False


class MappingRule(BaseModel):
    """Declarative rule mapping IS assets and flows to a ThreatDefinition."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(..., min_length=1)
    threat_id: str = Field(..., min_length=1)
    priority: int = Field(..., ge=1)
    match_mode: MatchMode = "per_asset"
    asset_types: list[str] = Field(default_factory=list)
    asset_keywords: list[str] = Field(default_factory=list)
    exposures: list[ExposureLevel] = Field(default_factory=list)
    min_cia: Optional[int] = Field(default=None, ge=1, le=4)
    max_existing_maturity: Optional[int] = Field(default=None, ge=0, le=4)
    flow_conditions: Optional[FlowConditions] = None
    rationale: str = Field(..., min_length=1)

    @field_validator("exposures", mode="before")
    @classmethod
    def normalize_exposures(cls, value: object) -> object:
        """Accept lowercase exposure names matching ExposureLevel."""
        if isinstance(value, list):
            return [item.strip().lower() if isinstance(item, str) else item for item in value]
        return value


class MatchedThreatScenario(BaseModel):
    """Stage 2 output consumed by Stage 3 deterministic ISO 27005 risk scoring."""

    model_config = ConfigDict(extra="forbid")

    threat_id: str = Field(..., min_length=1)
    threat_title: str = Field(..., min_length=1)
    layer: str = Field(..., min_length=1)
    scenario_description: str = Field(..., min_length=1)
    taxonomy_refs: list[str] = Field(..., min_length=1)
    affected_cia: list[CIADimension] = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)
    target_asset_ids: list[str] = Field(..., min_length=1)
    target_asset_label: str = Field(..., min_length=1)
    matched_rule_id: str = Field(..., min_length=1)
    match_reasons: list[str] = Field(default_factory=list)


def _tokenize(text: str) -> set[str]:
    """Split text into lowercase alphanumeric/underscore tokens."""
    normalized = text.lower().replace("-", "_").replace(" ", "_")
    raw_tokens = set(re.split(r"[^a-z0-9_]+", text.lower()))
    underscored_tokens = set(re.split(r"[^a-z0-9_]+", normalized))
    return {tok for tok in (raw_tokens | underscored_tokens) if tok}


def _keyword_matches_text(keywords: list[str], text: str) -> list[str]:
    """Return sorted keywords that match token boundaries or snake_case substrings."""
    if not keywords or not text:
        return []
    tokens = _tokenize(text)
    normalized_text = re.sub(r"[^a-z0-9]+", "_", text.lower())
    hits: list[str] = []
    for kw in keywords:
        kw_norm = kw.strip().lower()
        if kw_norm in tokens or (len(kw_norm) >= 3 and kw_norm in normalized_text.split("_")):
            hits.append(kw)
    return sorted(set(hits))


def load_threats(threats_path: Path | None = None) -> dict[str, ThreatDefinition]:
    """Load and validate threat scenarios from YAML indexed by threat_id."""
    path = threats_path or DEFAULT_THREATS_PATH
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_threats = payload.get("threats", [])
    threats: dict[str, ThreatDefinition] = {}
    for entry in raw_threats:
        threat = ThreatDefinition.model_validate(entry)
        if threat.threat_id in threats:
            raise ValueError(f"Duplicate threat_id '{threat.threat_id}' in {path}")
        threats[threat.threat_id] = threat
    return threats


def load_mapping_rules(
    rules_path: Path | None = None,
    threats: dict[str, ThreatDefinition] | None = None,
) -> list[MappingRule]:
    """Load and validate deterministic mapping rules sorted by (priority, rule_id)."""
    path = rules_path or DEFAULT_MAPPING_RULES_PATH
    payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_rules = payload.get("rules", [])
    rules: list[MappingRule] = []
    seen_ids: set[str] = set()

    for entry in raw_rules:
        rule = MappingRule.model_validate(entry)
        if rule.rule_id in seen_ids:
            raise ValueError(f"Duplicate rule_id '{rule.rule_id}' in {path}")
        seen_ids.add(rule.rule_id)
        if threats is not None and rule.threat_id not in threats:
            raise ValueError(
                f"MappingRule '{rule.rule_id}' references unknown threat_id '{rule.threat_id}'"
            )
        rules.append(rule)

    return sorted(rules, key=lambda r: (r.priority, r.rule_id))


def resolve_control_maturity(
    is_input: InformationSystemInput,
    control_family: str,
    asset_ids: list[str],
) -> int:
    """Resolve conservative control maturity (0..4) for a control family and asset scope.

    Follows Day-1 decisions: asset-scoped controls take priority over org-wide
    controls (`asset_ids == []`); if multiple match, the minimum maturity applies.
    """
    target_set = set(asset_ids)
    asset_scoped = [
        ctl.maturity
        for ctl in is_input.existing_controls
        if ctl.control_family == control_family and ctl.asset_ids and (set(ctl.asset_ids) & target_set)
    ]
    if asset_scoped:
        return min(asset_scoped)

    org_wide = [
        ctl.maturity
        for ctl in is_input.existing_controls
        if ctl.control_family == control_family and not ctl.asset_ids
    ]
    if org_wide:
        return min(org_wide)

    return 0


def _asset_label(asset: Asset) -> str:
    """Return a readable label for a target asset."""
    return asset.name.strip() or asset.id


def _asset_matches_selector(rule: MappingRule, asset: Asset) -> list[str]:
    """Check asset type/keyword, exposure, and CIA filters; return match reasons."""
    reasons: list[str] = []

    if rule.asset_types or rule.asset_keywords:
        type_match = asset.type in rule.asset_types
        allow_keyword_fallback = (not rule.asset_types) or (asset.type not in STANDARD_ASSET_TYPES)
        kw_hits = (
            _keyword_matches_text(rule.asset_keywords, f"{asset.type} {asset.name}")
            if allow_keyword_fallback
            else []
        )
        if not type_match and not kw_hits:
            return []
        if type_match:
            reasons.append(f"asset.type={asset.type}")
        if kw_hits:
            reasons.append(f"asset.keywords={','.join(kw_hits)}")

    if rule.exposures and asset.exposure not in rule.exposures:
        return []
    if rule.exposures:
        reasons.append(f"asset.exposure={asset.exposure.value}")

    if rule.min_cia is not None and asset.cia_req.max_impact < rule.min_cia:
        return []
    if rule.min_cia is not None:
        reasons.append(f"cia_max={asset.cia_req.max_impact}>={rule.min_cia}")

    return reasons


def _flows_touching_asset(asset_id: str, flows: list[DataFlow]) -> list[DataFlow]:
    """Return flows where asset_id is either source or destination."""
    return [flow for flow in flows if flow.src == asset_id or flow.dst == asset_id]


def _check_flow_conditions_for_asset(
    conditions: FlowConditions,
    asset: Asset,
    is_input: InformationSystemInput,
    asset_by_id: dict[str, Asset],
    system_graph: CanonicalSystemGraph | None,
) -> list[str]:
    """Evaluate flow predicates for a specific asset; empty list means no match."""
    reasons: list[str] = []
    touching = _flows_touching_asset(asset.id, is_input.data_flows)

    if conditions.requires_outbound_internal_flow:
        outbound_internal = [
            flow
            for flow in is_input.data_flows
            if flow.src == asset.id
            and flow.dst in asset_by_id
            and asset_by_id[flow.dst].exposure != ExposureLevel.INTERNET
        ]
        if not outbound_internal:
            return []
        if system_graph is not None:
            crossing_targets = {
                edge.dst for edge in system_graph.edges if edge.src == asset.id and edge.crosses_trust_boundary
            }
            if crossing_targets:
                reasons.append(f"outbound_trust_boundary_pivot->{','.join(sorted(crossing_targets))}")
        if not reasons:
            reasons.append(
                f"outbound_internal_flow->{','.join(sorted(f.dst for f in outbound_internal))}"
            )

    if conditions.requires_inbound_cross_zone_flow:
        inbound_cross_zone: list[str] = []
        if system_graph is not None:
            inbound_cross_zone = [
                edge.src
                for edge in system_graph.edges
                if edge.dst == asset.id and edge.crosses_trust_boundary
            ]
        else:
            exposure_rank = {
                ExposureLevel.INTERNET: 4,
                ExposureLevel.PARTNER_VPN: 3,
                ExposureLevel.INTERNAL: 2,
                ExposureLevel.AIR_GAPPED: 1,
            }
            dst_zone = (asset.trust_zone or asset.exposure.value).strip().lower()
            for flow in is_input.data_flows:
                if flow.dst != asset.id:
                    continue
                if flow.src not in asset_by_id:
                    inbound_cross_zone.append(flow.src)
                    continue
                src_asset = asset_by_id[flow.src]
                src_zone = (src_asset.trust_zone or src_asset.exposure.value).strip().lower()
                if src_zone != dst_zone or exposure_rank[src_asset.exposure] > exposure_rank[asset.exposure]:
                    inbound_cross_zone.append(flow.src)
        if not inbound_cross_zone:
            return []
        reasons.append(f"inbound_cross_zone_from={','.join(sorted(set(inbound_cross_zone)))}")

    if conditions.weak_auth_keywords:
        auth_hits: list[str] = []
        for flow in touching:
            hits = _keyword_matches_text(conditions.weak_auth_keywords, flow.auth)
            auth_hits.extend(hits)
        if not auth_hits:
            return []
        reasons.append(f"flow.auth={','.join(sorted(set(auth_hits)))}")

    if conditions.sensitive_data_keywords:
        data_hits: list[str] = []
        for flow in touching:
            if flow.dst == asset.id or flow.src == asset.id:
                hits = _keyword_matches_text(conditions.sensitive_data_keywords, flow.data_class)
                data_hits.extend(hits)
        if not data_hits:
            return []
        reasons.append(f"flow.data_class={','.join(sorted(set(data_hits)))}")

    if conditions.cleartext_protocols:
        proto_hits: list[str] = []
        for flow in touching:
            hits = _keyword_matches_text(conditions.cleartext_protocols, flow.protocol)
            proto_hits.extend(hits)
        if not proto_hits:
            return []
        reasons.append(f"flow.protocol={','.join(sorted(set(proto_hits)))}")

    return reasons


def _match_per_asset(
    rule: MappingRule,
    threat: ThreatDefinition,
    is_input: InformationSystemInput,
    asset_by_id: dict[str, Asset],
    system_graph: CanonicalSystemGraph | None,
) -> list[MatchedThreatScenario]:
    """Match a per_asset rule across all qualifying assets."""
    matches: list[MatchedThreatScenario] = []
    for asset in is_input.assets:
        reasons = _asset_matches_selector(rule, asset)
        if not reasons:
            continue

        if rule.max_existing_maturity is not None:
            maturity = resolve_control_maturity(is_input, threat.control_family, [asset.id])
            if maturity > rule.max_existing_maturity:
                continue
            reasons.append(f"maturity({threat.control_family})={maturity}<={rule.max_existing_maturity}")

        if rule.flow_conditions is not None:
            flow_reasons = _check_flow_conditions_for_asset(
                rule.flow_conditions, asset, is_input, asset_by_id, system_graph
            )
            if not flow_reasons:
                continue
            reasons.extend(flow_reasons)

        matches.append(
            MatchedThreatScenario(
                threat_id=threat.threat_id,
                threat_title=threat.title,
                layer=threat.layer,
                scenario_description=threat.scenario_description,
                taxonomy_refs=list(threat.taxonomy_refs),
                affected_cia=list(threat.affected_cia),
                control_family=threat.control_family,
                target_asset_ids=[asset.id],
                target_asset_label=_asset_label(asset),
                matched_rule_id=rule.rule_id,
                match_reasons=reasons,
            )
        )
    return matches


def _match_per_flow_target(
    rule: MappingRule,
    threat: ThreatDefinition,
    is_input: InformationSystemInput,
    asset_by_id: dict[str, Asset],
) -> list[MatchedThreatScenario]:
    """Match flow-driven threats (e.g., cleartext protocols) to their target asset."""
    if rule.flow_conditions is None or not rule.flow_conditions.cleartext_protocols:
        return []

    matches: list[MatchedThreatScenario] = []
    for flow in is_input.data_flows:
        proto_hits = _keyword_matches_text(rule.flow_conditions.cleartext_protocols, flow.protocol)
        if not proto_hits:
            continue

        target_id = flow.dst if flow.dst in asset_by_id else flow.src
        if target_id not in asset_by_id:
            continue
        asset = asset_by_id[target_id]
        if rule.min_cia is not None and asset.cia_req.max_impact < rule.min_cia:
            continue

        matches.append(
            MatchedThreatScenario(
                threat_id=threat.threat_id,
                threat_title=threat.title,
                layer=threat.layer,
                scenario_description=threat.scenario_description,
                taxonomy_refs=list(threat.taxonomy_refs),
                affected_cia=list(threat.affected_cia),
                control_family=threat.control_family,
                target_asset_ids=[asset.id],
                target_asset_label=_asset_label(asset),
                matched_rule_id=rule.rule_id,
                match_reasons=[
                    f"cleartext_flow={flow.src}->{flow.dst}",
                    f"protocol={','.join(proto_hits)}",
                ],
            )
        )
    return matches


def _match_siem_or_org_fallback(
    rule: MappingRule,
    threat: ThreatDefinition,
    is_input: InformationSystemInput,
) -> list[MatchedThreatScenario]:
    """Target dedicated logging/SIEM assets, or fall back to highest-criticality asset."""
    siem_assets: list[tuple[Asset, list[str]]] = []
    for asset in is_input.assets:
        hits = _keyword_matches_text(
            rule.asset_keywords, f"{asset.type} {asset.name} {asset.tech_stack}"
        )
        if hits:
            siem_assets.append((asset, hits))

    matches: list[MatchedThreatScenario] = []
    if siem_assets:
        for asset, hits in siem_assets:
            maturity = resolve_control_maturity(is_input, threat.control_family, [asset.id])
            if rule.max_existing_maturity is not None and maturity > rule.max_existing_maturity:
                continue
            matches.append(
                MatchedThreatScenario(
                    threat_id=threat.threat_id,
                    threat_title=threat.title,
                    layer=threat.layer,
                    scenario_description=threat.scenario_description,
                    taxonomy_refs=list(threat.taxonomy_refs),
                    affected_cia=list(threat.affected_cia),
                    control_family=threat.control_family,
                    target_asset_ids=[asset.id],
                    target_asset_label=_asset_label(asset),
                    matched_rule_id=rule.rule_id,
                    match_reasons=[
                        f"siem_asset_keywords={','.join(hits)}",
                        f"maturity({threat.control_family})={maturity}",
                    ],
                )
            )
        return matches

    # Fallback: evaluate org-wide logging/IR readiness against the most critical asset
    sorted_assets = sorted(
        is_input.assets,
        key=lambda a: (-a.cia_req.max_impact, a.id),
    )
    anchor_asset = sorted_assets[0]
    maturity = resolve_control_maturity(is_input, threat.control_family, [anchor_asset.id])
    if rule.max_existing_maturity is not None and maturity > rule.max_existing_maturity:
        return []

    return [
        MatchedThreatScenario(
            threat_id=threat.threat_id,
            threat_title=threat.title,
            layer=threat.layer,
            scenario_description=threat.scenario_description,
            taxonomy_refs=list(threat.taxonomy_refs),
            affected_cia=list(threat.affected_cia),
            control_family=threat.control_family,
            target_asset_ids=[anchor_asset.id],
            target_asset_label=f"{_asset_label(anchor_asset)} (Org Logging / IR Scope)",
            matched_rule_id=rule.rule_id,
            match_reasons=[
                "org_siem_fallback=no_dedicated_siem_asset",
                f"maturity({threat.control_family})={maturity}",
            ],
        )
    ]


def match_threats(
    is_input: InformationSystemInput,
    system_graph: CanonicalSystemGraph | None = None,
    threats_path: Path | None = None,
    rules_path: Path | None = None,
) -> list[MatchedThreatScenario]:
    """Match an InformationSystemInput against deterministic YAML threat rules.

    Returns deduplicated MatchedThreatScenario objects ordered deterministically
    by rule priority, threat_id, and target_asset_ids.
    """
    threats = load_threats(threats_path)
    rules = load_mapping_rules(rules_path, threats=threats)
    asset_by_id = {asset.id: asset for asset in is_input.assets}

    deduped: list[tuple[int, MatchedThreatScenario]] = []
    seen_keys: set[tuple[str, tuple[str, ...]]] = set()

    for rule in rules:
        threat = threats[rule.threat_id]
        if rule.match_mode == "per_asset":
            candidates = _match_per_asset(rule, threat, is_input, asset_by_id, system_graph)
        elif rule.match_mode == "per_flow_target":
            candidates = _match_per_flow_target(rule, threat, is_input, asset_by_id)
        else:
            candidates = _match_siem_or_org_fallback(rule, threat, is_input)

        for candidate in candidates:
            key = (candidate.threat_id, tuple(sorted(candidate.target_asset_ids)))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            deduped.append((rule.priority, candidate))

    deduped.sort(
        key=lambda item: (
            item[0],
            item[1].threat_id,
            tuple(item[1].target_asset_ids),
        )
    )
    return [item[1] for item in deduped]
