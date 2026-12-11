"""domain / system / models / process: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field


class BusinessProcess(BaseModel):
    """Critical business process supported by the information system."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    criticality: int = Field(..., ge=1, le=4)
    rto_hours: float = Field(..., gt=0)
