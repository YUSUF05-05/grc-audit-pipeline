"""Validate the information system payload supplied to matching."""

from model.backend.system import InformationSystemInput
from model.dataset import ExposureLevel

from .validation import ensure_unique_ids


def _normalize_asset_exposure(asset: object) -> object:
    if not isinstance(asset, dict) or not isinstance(exposure := asset.get("exposure"), str):
        return asset
    normalized = exposure.strip().lower()
    if normalized == "restricted":
        normalized = ExposureLevel.AIR_GAPPED.value
    return {**asset, "exposure": normalized}


def validate_system(document: object) -> InformationSystemInput:
    if isinstance(document, dict) and isinstance(assets := document.get("assets"), list):
        document = {**document, "assets": [_normalize_asset_exposure(asset) for asset in assets]}

    system = InformationSystemInput.model_validate(document)
    ensure_unique_ids([process.id for process in system.business_processes], "business_process")
    asset_ids = [asset.id for asset in system.assets]
    ensure_unique_ids(asset_ids, "asset")
    asset_id_set = set(asset_ids)

    for idx, flow in enumerate(system.data_flows):
        if flow.src == flow.dst:
            raise ValueError(f"DataFlow[{idx}] cannot be a self-loop ('{flow.src}' -> '{flow.dst}').")
        if flow.src not in asset_id_set and flow.dst not in asset_id_set:
            raise ValueError(
                f"DataFlow[{idx}] ('{flow.src}' -> '{flow.dst}') must reference at least one declared asset."
            )

    for idx, control in enumerate(system.existing_controls):
        unknown_assets = [asset_id for asset_id in control.asset_ids if asset_id not in asset_id_set]
        if unknown_assets:
            raise ValueError(f"ExistingControl[{idx}] references unknown asset_ids: {', '.join(unknown_assets)}")
    return system
