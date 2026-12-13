"""Rendered bytes held inside the computation process."""

from pydantic import BaseModel, ConfigDict, Field

from .format import ExportFormat


class RenderedArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: ExportFormat
    filename: str = Field(min_length=1)
    content: bytes = Field(min_length=1)
