"""common / models / base: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from pydantic import ConfigDict


class ContractModel(BaseModel):
    """Shared base for contract models that reject unknown fields."""

    model_config = ConfigDict(extra="forbid")
