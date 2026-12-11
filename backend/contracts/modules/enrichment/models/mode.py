"""modules / enrichment / models / mode: shared types with no infrastructure access."""

from __future__ import annotations

from enum import Enum


class EnrichmentMode(str, Enum):
    LLM = "llm"
    TEMPLATE = "template"
