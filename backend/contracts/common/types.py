"""common / types: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import Field
from typing import Annotated


Identifier = Annotated[str, Field(min_length=1, pattern=r"^\S+$")]


NonEmptyText = Annotated[str, Field(min_length=1, pattern=r"\S")]


Sha256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
