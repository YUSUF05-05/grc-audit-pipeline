"""Information system assets."""

from __future__ import annotations

from model.dataset import ExposureLevel
from model.backend.system.cia import CIARequirement
from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from typing import Annotated, Optional
from pydantic import StringConstraints


class Asset(BaseModel):
    """Technical or organizational asset in the target information system."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    name: str = Field(default="")
    type: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z][a-z0-9_]*$")]
    exposure: ExposureLevel
    cia_req: CIARequirement
    tech_stack: str = Field(..., min_length=1)
    trust_zone: Optional[str] = None
