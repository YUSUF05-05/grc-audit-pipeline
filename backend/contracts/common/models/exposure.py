"""common / models / exposure: shared types with no infrastructure access."""

from __future__ import annotations

from enum import Enum


class ExposureLevel(str, Enum):
    """Network exposure levels aligned with Stage 3 base likelihood scoring."""

    INTERNET = "internet"
    PARTNER_VPN = "partner_vpn"
    INTERNAL = "internal"
    AIR_GAPPED = "air_gapped"
