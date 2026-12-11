"""modules / export / models / artifact: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.types import Identifier
from backend.contracts.modules.export.models.format import ExportFormat
from pydantic import Field


class RenderedArtifact(ContractModel):
    """In-process renderer result. Raw bytes must not be placed on a task queue."""

    format: ExportFormat
    filename: Identifier
    content: bytes = Field(min_length=1)
