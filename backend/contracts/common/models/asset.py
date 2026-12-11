"""common / models / asset: shared types with no infrastructure access."""

from __future__ import annotations

from enum import Enum


class AssetType(str, Enum):
    """Standard information system asset categories across target profiles."""

    WEB_API = "web_api"
    DATABASE = "database"
    IAM = "iam"
    CLOUD_STORAGE = "cloud_storage"
    WORKSTATION = "workstation"
    CICD = "cicd"
    APP_SERVER = "app_server"
    BACKUP_STORAGE = "backup_storage"
    ERP = "erp"
    NETWORK_GATEWAY = "network_gateway"
