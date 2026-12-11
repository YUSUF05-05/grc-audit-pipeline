"""modules / export / models / format: shared types with no infrastructure access."""

from __future__ import annotations

from enum import Enum


class ExportFormat(str, Enum):
    PDF = "pdf"
    XLSX = "xlsx"
