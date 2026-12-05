"""Canonical input, system-graph, and GRC assessment output schemas for AuditFlow GRC."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA_VERSION = "1.0.0"

_SNAKE_CASE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_UPPER_SNAKE_CASE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


class ExposureLevel(str, Enum):
    """Network exposure levels aligned with Stage 3 base likelihood scoring."""

    INTERNET = "internet"
    PARTNER_VPN = "partner_vpn"
    INTERNAL = "internal"
    AIR_GAPPED = "air_gapped"


class AssetType(str, Enum):
    """Standard information system asset categories across target profiles."""

    WEB_API = "web_api"
    DATABASE = "database"
    IAM = "iam"
    CLOUD_STORAGE = "cloud_storage"
    WORKSTATION = "workstation"
    CICD = "cicd"
    APP_SERVER = "app_server"
    BACKUP_STORAGE = "backup_storage"
    ERP = "erp"
    NETWORK_GATEWAY = "network_gateway"


class ControlFamily(str, Enum):
    """Standard security control families used for maturity dampening."""

    IAM_MFA = "IAM_MFA"
    WAF_API = "WAF_API"
    BACKUP_IMMUTABLE = "BACKUP_IMMUTABLE"
    ENCRYPTION = "ENCRYPTION"
    LOGGING_SIEM = "LOGGING_SIEM"
    SDLC_CI = "SDLC_CI"
    NETWORK_SEGMENTATION = "NETWORK_SEGMENTATION"
    PATCH_VULN_MGMT = "PATCH_VULN_MGMT"


class RiskRating(str, Enum):
    """4x4 risk matrix severity bands."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class TreatmentDecision(str, Enum):
    """ISO/IEC 27005 risk treatment options."""

    MITIGATE = "Mitigate"
    TRANSFER = "Transfer"
    MITIGATE_TRANSFER = "Mitigate + Transfer"
    AVOID = "Avoid"
    ACCEPT = "Accept"


class PriorityLevel(str, Enum):
    """Risk treatment execution priority tiers."""

    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    NONE = "NONE"


def score_to_rating(score: int) -> RiskRating:
    """Map a 1-16 risk score onto the 4x4 matrix severity band."""
    if not 1 <= score <= 16:
        raise ValueError(f"Risk score must be between 1 and 16, got {score}")
    if score <= 3:
        return RiskRating.LOW
    if score <= 6:
        return RiskRating.MEDIUM
    if score <= 9:
        return RiskRating.HIGH
    return RiskRating.CRITICAL


def _ensure_unique_ids(ids: list[str], entity_name: str) -> None:
    """Raise ValueError if any identifier is duplicated within an entity collection."""
    seen: set[str] = set()
    duplicates: list[str] = []
    for item_id in ids:
        if item_id in seen and item_id not in duplicates:
            duplicates.append(item_id)
        seen.add(item_id)
    if duplicates:
        raise ValueError(f"Duplicate {entity_name} ID(s): {', '.join(duplicates)}")


# ---------------------------------------------------------------------------
# Canonical Input Models
# ---------------------------------------------------------------------------


class CIARequirement(BaseModel):
    """Confidentiality, Integrity, and Availability ratings on a 1-4 scale."""

    model_config = ConfigDict(extra="forbid")

    C: int = Field(..., ge=1, le=4, description="Confidentiality requirement (1-4)")
    I: int = Field(..., ge=1, le=4, description="Integrity requirement (1-4)")
    A: int = Field(..., ge=1, le=4, description="Availability requirement (1-4)")

    @property
    def max_impact(self) -> int:
        """Return the highest CIA dimension as overall impact."""
        return max(self.C, self.I, self.A)


class OrganizationContext(BaseModel):
    """Organizational metadata, compliance targets, and risk appetite threshold."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Target Organization", min_length=1)
    sector: str = Field(..., min_length=1)
    compliance_targets: list[str] = Field(default_factory=list)
    risk_appetite_threshold: int = Field(
        default=6,
        ge=1,
        le=16,
        description="Scores >= threshold require mandatory treatment; scores < threshold are acceptable.",
    )


class BusinessProcess(BaseModel):
    """Critical business process supported by the information system."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    criticality: int = Field(..., ge=1, le=4)
    rto_hours: float = Field(..., gt=0)


class Asset(BaseModel):
    """Technical or organizational asset in the target information system."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    name: str = Field(default="")
    type: str = Field(..., min_length=1)
    exposure: ExposureLevel
    cia_req: CIARequirement
    tech_stack: str = Field(..., min_length=1)
    trust_zone: Optional[str] = None

    @field_validator("type")
    @classmethod
    def validate_asset_type(cls, value: str) -> str:
        """Accept standard AssetType values or custom lowercase snake_case types."""
        cleaned = value.strip()
        if cleaned in {member.value for member in AssetType}:
            return cleaned
        if _SNAKE_CASE_RE.match(cleaned):
            return cleaned
        raise ValueError(
            f"Asset type '{value}' must be a standard AssetType or lowercase snake_case identifier."
        )

    @field_validator("exposure", mode="before")
    @classmethod
    def normalize_exposure(cls, value: object) -> object:
        """Normalize exposure strings and map legacy 'restricted' to 'air_gapped'."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized == "restricted":
                return ExposureLevel.AIR_GAPPED.value
            return normalized
        return value


class DataFlow(BaseModel):
    """Directed communication or data flow between actors and/or assets."""

    model_config = ConfigDict(extra="forbid")

    src: str = Field(..., min_length=1)
    dst: str = Field(..., min_length=1)
    protocol: str = Field(..., min_length=1)
    auth: str = Field(..., min_length=1)
    data_class: str = Field(..., min_length=1)


class ExistingControl(BaseModel):
    """Existing security control family and current maturity score (0-4)."""

    model_config = ConfigDict(extra="forbid")

    control_family: str = Field(..., min_length=1)
    maturity: int = Field(..., ge=0, le=4)
    description: str = Field(default="")
    asset_ids: list[str] = Field(
        default_factory=list,
        description="Optional asset scope; empty list applies organization-wide.",
    )

    @field_validator("control_family")
    @classmethod
    def validate_control_family(cls, value: str) -> str:
        """Accept standard ControlFamily values or custom UPPER_SNAKE_CASE identifiers."""
        cleaned = value.strip()
        if cleaned in {member.value for member in ControlFamily}:
            return cleaned
        if _UPPER_SNAKE_CASE_RE.match(cleaned):
            return cleaned
        raise ValueError(
            f"Control family '{value}' must be a standard ControlFamily or UPPER_SNAKE_CASE identifier."
        )


class InformationSystemInput(BaseModel):
    """Root canonical input payload accepted by Stage 1 ingestion and POST /assessments."""

    model_config = ConfigDict(extra="forbid")

    organization_context: OrganizationContext
    business_processes: list[BusinessProcess] = Field(..., min_length=1)
    assets: list[Asset] = Field(..., min_length=1)
    data_flows: list[DataFlow] = Field(default_factory=list)
    existing_controls: list[ExistingControl] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_cross_references(self) -> InformationSystemInput:
        """Validate unique IDs and referential integrity across assets, flows, and controls."""
        _ensure_unique_ids([proc.id for proc in self.business_processes], "business_process")
        asset_ids = [asset.id for asset in self.assets]
        _ensure_unique_ids(asset_ids, "asset")
        asset_id_set = set(asset_ids)

        for idx, flow in enumerate(self.data_flows):
            if flow.src == flow.dst:
                raise ValueError(
                    f"DataFlow[{idx}] cannot be a self-loop ('{flow.src}' -> '{flow.dst}')."
                )
            if flow.src not in asset_id_set and flow.dst not in asset_id_set:
                raise ValueError(
                    f"DataFlow[{idx}] ('{flow.src}' -> '{flow.dst}') must reference at least one declared asset."
                )

        for idx, control in enumerate(self.existing_controls):
            unknown_assets = [aid for aid in control.asset_ids if aid not in asset_id_set]
            if unknown_assets:
                raise ValueError(
                    f"ExistingControl[{idx}] references unknown asset_ids: {', '.join(unknown_assets)}"
                )

        return self


# ---------------------------------------------------------------------------
# Stage 1 Canonical System Graph Models
# ---------------------------------------------------------------------------


class GraphNode(BaseModel):
    """Normalized node in the system architecture graph (asset or external actor)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    kind: Literal["asset", "external_actor"]
    asset_type: Optional[str] = None
    trust_zone: str = Field(..., min_length=1)
    exposure: Optional[ExposureLevel] = None
    cia_max: Optional[int] = Field(default=None, ge=1, le=4)


class GraphEdge(BaseModel):
    """Normalized directed data flow edge with trust-boundary annotation."""

    model_config = ConfigDict(extra="forbid")

    src: str = Field(..., min_length=1)
    dst: str = Field(..., min_length=1)
    protocol: str = Field(..., min_length=1)
    auth: str = Field(..., min_length=1)
    data_class: str = Field(..., min_length=1)
    crosses_trust_boundary: bool = False


class CanonicalSystemGraph(BaseModel):
    """Normalized system graph output by Stage 1 for Stage 2 and Mermaid UI."""

    model_config = ConfigDict(extra="forbid")

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)
    trust_zones: dict[str, list[str]] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Stage 2-4 Assessment Output Models
# ---------------------------------------------------------------------------


class RiskItem(BaseModel):
    """Evaluated threat scenario scored deterministically on the 4x4 ISO 27005 matrix."""

    model_config = ConfigDict(extra="forbid")

    risk_id: str = Field(..., min_length=1)
    layer: str = Field(..., min_length=1)
    target_asset_ids: list[str] = Field(..., min_length=1)
    target_asset_label: str = Field(..., min_length=1)
    threat_id: str = Field(..., min_length=1)
    threat_title: str = Field(..., min_length=1)
    scenario_description: str = Field(..., min_length=1)
    taxonomy_refs: list[str] = Field(..., min_length=1)
    control_family: str = Field(..., min_length=1)
    existing_control_summary: str = Field(..., min_length=1)
    control_maturity: int = Field(..., ge=0, le=4)
    cia_impact: CIARequirement
    impact: int = Field(..., ge=1, le=4)
    base_likelihood: int = Field(..., ge=1, le=4)
    likelihood: int = Field(..., ge=1, le=4)
    score: int = Field(..., ge=1, le=16)
    rating: RiskRating
    exceeds_appetite: bool

    @model_validator(mode="after")
    def validate_scoring_invariants(self) -> RiskItem:
        """Ensure impact, score, and severity rating follow the deterministic formula."""
        if self.impact != self.cia_impact.max_impact:
            raise ValueError(
                f"Risk '{self.risk_id}': impact ({self.impact}) must equal max(C, I, A) ({self.cia_impact.max_impact})."
            )
        expected_score = self.likelihood * self.impact
        if self.score != expected_score:
            raise ValueError(
                f"Risk '{self.risk_id}': score ({self.score}) must equal likelihood * impact ({expected_score})."
            )
        expected_rating = score_to_rating(self.score)
        if self.rating != expected_rating:
            raise ValueError(
                f"Risk '{self.risk_id}': rating ({self.rating.value}) does not match score {self.score} ({expected_rating.value})."
            )
        return self


class HeatmapCell(BaseModel):
    """Single cell at (likelihood, impact) in the 4x4 risk matrix."""

    model_config = ConfigDict(extra="forbid")

    likelihood: int = Field(..., ge=1, le=4)
    impact: int = Field(..., ge=1, le=4)
    score: int = Field(..., ge=1, le=16)
    rating: RiskRating
    count: int = Field(..., ge=0)
    risk_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_cell_invariants(self) -> HeatmapCell:
        """Verify cell score, rating, and count match coordinates and risk list."""
        expected_score = self.likelihood * self.impact
        if self.score != expected_score:
            raise ValueError(
                f"HeatmapCell({self.likelihood}, {self.impact}): score {self.score} != {expected_score}."
            )
        expected_rating = score_to_rating(self.score)
        if self.rating != expected_rating:
            raise ValueError(
                f"HeatmapCell({self.likelihood}, {self.impact}): rating {self.rating.value} != {expected_rating.value}."
            )
        if self.count != len(self.risk_ids):
            raise ValueError(
                f"HeatmapCell({self.likelihood}, {self.impact}): count {self.count} != len(risk_ids) {len(self.risk_ids)}."
            )
        return self


class HeatmapMatrix(BaseModel):
    """Complete 4x4 risk heatmap containing all 16 (likelihood, impact) cells."""

    model_config = ConfigDict(extra="forbid")

    cells: list[HeatmapCell] = Field(..., min_length=16, max_length=16)

    @model_validator(mode="after")
    def validate_full_grid(self) -> HeatmapMatrix:
        """Verify all 16 unique coordinates (1..4, 1..4) are represented once."""
        coords = {(cell.likelihood, cell.impact) for cell in self.cells}
        expected = {(l_val, i_val) for l_val in range(1, 5) for i_val in range(1, 5)}
        if coords != expected:
            missing = sorted(expected - coords)
            raise ValueError(f"HeatmapMatrix must contain all 16 coordinates; missing {missing}.")
        return self


class RTPItem(BaseModel):
    """Prioritized Risk Treatment Plan row mapped 1-to-1 to an evaluated risk."""

    model_config = ConfigDict(extra="forbid")

    risk_id: str = Field(..., min_length=1)
    decision: TreatmentDecision
    iso_27001_controls: list[str] = Field(default_factory=list)
    cis_v8_controls: list[str] = Field(default_factory=list)
    implementation_actions: str = Field(..., min_length=1)
    owner_role: str = Field(..., min_length=1)
    priority: PriorityLevel
    horizon: str = Field(..., min_length=1)
    target_maturity: int = Field(..., ge=0, le=4)
    residual_likelihood: int = Field(..., ge=1, le=4)
    residual_impact: int = Field(..., ge=1, le=4)
    residual_score: int = Field(..., ge=1, le=16)
    residual_rating: RiskRating
    requires_ciso_signoff: bool = False

    @model_validator(mode="after")
    def validate_residual_invariants(self) -> RTPItem:
        """Verify residual score and rating match residual likelihood * residual impact."""
        expected_score = self.residual_likelihood * self.residual_impact
        if self.residual_score != expected_score:
            raise ValueError(
                f"RTP '{self.risk_id}': residual_score ({self.residual_score}) != {expected_score}."
            )
        expected_rating = score_to_rating(self.residual_score)
        if self.residual_rating != expected_rating:
            raise ValueError(
                f"RTP '{self.risk_id}': residual_rating ({self.residual_rating.value}) != {expected_rating.value}."
            )
        return self


class ControlAuditCard(BaseModel):
    """Actionable engineering & audit verification card generated per treated risk."""

    model_config = ConfigDict(extra="forbid")

    card_id: str = Field(..., min_length=1)
    risk_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    priority: PriorityLevel
    mandatory: bool = True
    iso_27001_controls: list[str] = Field(..., min_length=1)
    cis_v8_controls: list[str] = Field(..., min_length=1)
    target_assets: list[str] = Field(..., min_length=1)
    engineering_steps: list[str] = Field(..., min_length=1)
    verification_checklist: list[str] = Field(..., min_length=1)
    kpis_kris: list[str] = Field(..., min_length=1)
    narrative_enriched: bool = False


class AssessmentSummary(BaseModel):
    """Executive risk counts derived deterministically from evaluated risks and RTP."""

    model_config = ConfigDict(extra="forbid")

    total_risks: int = Field(..., ge=0)
    critical_count: int = Field(..., ge=0)
    high_count: int = Field(..., ge=0)
    medium_count: int = Field(..., ge=0)
    low_count: int = Field(..., ge=0)
    above_appetite_count: int = Field(..., ge=0)
    post_treatment_above_appetite_count: int = Field(..., ge=0)


class AssessmentResponse(BaseModel):
    """Full API contract returned by POST/GET /api/v1/assessments and consumed by UI/exporters."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    assessment_id: str = Field(..., min_length=1)
    created_at: datetime
    organization_context: OrganizationContext
    summary: AssessmentSummary
    system_graph: CanonicalSystemGraph
    risk_evaluation: list[RiskItem]
    heatmap: HeatmapMatrix
    rtp: list[RTPItem]
    audit_cards: list[ControlAuditCard]

    @model_validator(mode="after")
    def validate_response_consistency(self) -> AssessmentResponse:
        """Verify summary counts, heatmap coordinates, and RTP/card cross-references."""
        risk_ids = [risk.risk_id for risk in self.risk_evaluation]
        _ensure_unique_ids(risk_ids, "risk")
        _ensure_unique_ids([item.risk_id for item in self.rtp], "rtp")
        _ensure_unique_ids([card.card_id for card in self.audit_cards], "audit_card")

        risk_by_id = {risk.risk_id: risk for risk in self.risk_evaluation}

        for item in self.rtp:
            if item.risk_id not in risk_by_id:
                raise ValueError(f"RTP item references unknown risk_id '{item.risk_id}'.")

        for card in self.audit_cards:
            if card.risk_id not in risk_by_id:
                raise ValueError(
                    f"ControlAuditCard '{card.card_id}' references unknown risk_id '{card.risk_id}'."
                )

        threshold = self.organization_context.risk_appetite_threshold
        expected_counts = {
            "total_risks": len(self.risk_evaluation),
            "critical_count": sum(1 for r in self.risk_evaluation if r.rating == RiskRating.CRITICAL),
            "high_count": sum(1 for r in self.risk_evaluation if r.rating == RiskRating.HIGH),
            "medium_count": sum(1 for r in self.risk_evaluation if r.rating == RiskRating.MEDIUM),
            "low_count": sum(1 for r in self.risk_evaluation if r.rating == RiskRating.LOW),
            "above_appetite_count": sum(1 for r in self.risk_evaluation if r.score >= threshold),
        }
        for field_name, expected_val in expected_counts.items():
            actual_val = getattr(self.summary, field_name)
            if actual_val != expected_val:
                raise ValueError(
                    f"AssessmentSummary.{field_name} ({actual_val}) does not match risk_evaluation ({expected_val})."
                )

        cell_map = {(cell.likelihood, cell.impact): list(cell.risk_ids) for cell in self.heatmap.cells}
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

        return self
