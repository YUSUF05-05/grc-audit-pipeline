"""modules / export / models / output: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.common.models.base import ContractModel
from backend.contracts.common.models.payload import PayloadReference
from backend.contracts.common.types import Identifier
from backend.contracts.modules.export.models.format import ExportFormat
from pydantic import Field


class ExportOutput(ContractModel):
    """Worker-published metadata after persisting the rendered content."""

    format: ExportFormat
    filename: Identifier
    content_type: Identifier
    size_bytes: int = Field(ge=1, strict=True)
    artifact: PayloadReference
