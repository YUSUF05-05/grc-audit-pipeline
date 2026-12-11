"""modules / scoring / types: shared types with no infrastructure access."""

from __future__ import annotations

from pydantic import Field
from typing import Annotated


Scale = Annotated[int, Field(ge=1, le=4, strict=True)]


Maturity = Annotated[int, Field(ge=0, le=4)]


Reduction = Annotated[int, Field(ge=0, le=4, strict=True)]
