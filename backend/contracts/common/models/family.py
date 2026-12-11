"""common / models / family: shared types with no infrastructure access."""

from __future__ import annotations

from enum import Enum


class ControlFamily(str, Enum):
    """Standard security control families used for maturity dampening."""

    IAM_MFA = "IAM_MFA"
    WAF_API = "WAF_API"
    BACKUP_IMMUTABLE = "BACKUP_IMMUTABLE"
    ENCRYPTION = "ENCRYPTION"
    LOGGING_SIEM = "LOGGING_SIEM"
    SDLC_CI = "SDLC_CI"
    NETWORK_SEGMENTATION = "NETWORK_SEGMENTATION"
    PATCH_VULN_MGMT = "PATCH_VULN_MGMT"
