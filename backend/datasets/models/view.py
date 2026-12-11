"""Configuration for assembling a module's typed view of dataset resources."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from backend.contracts.common.models.reference import ContractReference


@dataclass(frozen=True)
class RulesView:
    """Resource contracts a typed view requires and a data-only assembly function."""

    resources: Mapping[str, ContractReference]
    build: Callable[[Mapping[str, BaseModel]], dict[str, Any]]
