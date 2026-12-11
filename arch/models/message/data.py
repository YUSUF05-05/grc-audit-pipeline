"""Metadata with either inline bytes or an external storage reference."""

from dataclasses import dataclass

from arch.models.message.metadata import Metadata


@dataclass(frozen=True, slots=True)
class Data:
    meta: Metadata
    content: bytes | None = None
    reference: str | None = None
