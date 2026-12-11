"""modules / matching / models / conditions: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class FlowConditions(BaseModel):
    """Optional data-flow predicates evaluated by a mapping rule."""

    model_config = ConfigDict(extra="forbid")

    weak_auth_keywords: list[str] = Field(default_factory=list)
    cleartext_protocols: list[str] = Field(default_factory=list)
    sensitive_data_keywords: list[str] = Field(default_factory=list)
    requires_outbound_internal_flow: bool = False
    requires_inbound_cross_zone_flow: bool = False
