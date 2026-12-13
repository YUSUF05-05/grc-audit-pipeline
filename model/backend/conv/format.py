"""Supported export formats."""

from enum import Enum


class ExportFormat(str, Enum):
    PDF = "pdf"
    XLSX = "xlsx"
