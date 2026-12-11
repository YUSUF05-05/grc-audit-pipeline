"""datasets / types: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import BaseModel
from typing import TypeVar


PolicyT = TypeVar("PolicyT", bound=BaseModel)
