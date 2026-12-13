"""JSON-compatible export result for the existing job transport."""

from pydantic import BaseModel, ConfigDict, Field

from .format import ExportFormat


class ExportOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: ExportFormat
    filename: str = Field(min_length=1)
    content_type: str = Field(min_length=1)
    size_bytes: int = Field(ge=1, strict=True)
    content_base64: str = Field(min_length=1)
