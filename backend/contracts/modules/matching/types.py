"""modules / matching / types: shared types with no infrastructure access."""

from __future__ import annotations

from typing import Literal


CIADimension = Literal["C", "I", "A"]


MatchMode = Literal["per_asset", "per_flow_target", "siem_or_org_fallback"]
