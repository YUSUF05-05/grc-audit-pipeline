"""domain / graph / models / node: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.exposure import ExposureLevel
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from typing import Literal
from typing import Optional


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
