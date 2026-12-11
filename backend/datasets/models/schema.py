"""Configuration for decoding one versioned dataset resource."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


def _identity(document: BaseModel) -> BaseModel:
    return document


@dataclass(frozen=True)
class ResourceSchema:
    document_type: type[BaseModel]
    extract: Callable[[Any], BaseModel] = _identity
