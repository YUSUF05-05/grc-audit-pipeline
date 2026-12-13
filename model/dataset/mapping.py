"""Threat mapping rule data."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ExposureLevel(str, Enum):
    INTERNET = "internet"
    PARTNER_VPN = "partner_vpn"
    INTERNAL = "internal"
    AIR_GAPPED = "air_gapped"


class FlowConditions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weak_auth_keywords: list[str] = Field(default_factory=list)
    cleartext_protocols: list[str] = Field(default_factory=list)
    sensitive_data_keywords: list[str] = Field(default_factory=list)
    requires_outbound_internal_flow: bool = False
    requires_inbound_cross_zone_flow: bool = False


class MappingRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1)
    threat_id: str = Field(min_length=1)
    priority: int = Field(ge=1)
    match_mode: Literal["per_asset", "per_flow_target", "siem_or_org_fallback"] = "per_asset"
    asset_types: list[str] = Field(default_factory=list)
    asset_keywords: list[str] = Field(default_factory=list)
    exposures: list[ExposureLevel] = Field(default_factory=list)
    min_cia: int | None = Field(default=None, ge=1, le=4)
    max_existing_maturity: int | None = Field(default=None, ge=0, le=4)
    flow_conditions: FlowConditions | None = None
    rationale: str = Field(min_length=1)


class MappingCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"]
    description: str = ""
    rules: list[MappingRule] = Field(min_length=1)
