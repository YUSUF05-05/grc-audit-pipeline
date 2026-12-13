"""Prepare renderer output for JSON transport."""

from base64 import b64encode

from model.backend.conv import ExportOutput, RenderedArtifact
from model.src.stream import JSONValue


def render_output(artifact: RenderedArtifact, content_type: str) -> JSONValue:
    return ExportOutput(
        format=artifact.format,
        filename=artifact.filename,
        content_type=content_type,
        size_bytes=len(artifact.content),
        content_base64=b64encode(artifact.content).decode("ascii"),
    ).model_dump(mode="json")


__all__ = ("render_output",)
