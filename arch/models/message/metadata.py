"""Description of opaque payload content; schema interpretation belongs to units."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Metadata:
    id: str
    kind: str
    schema: str
    version: str
    content_type: str
    size: int | None = None
    checksum: str | None = None
    encoding: str | None = None
    filename: str | None = None
