"""Checks shared by the dataset contracts."""


def ensure_unique_ids(ids: list[str], entity_name: str) -> None:
    seen: set[str] = set()
    duplicates: list[str] = []
    for item_id in ids:
        if item_id in seen and item_id not in duplicates:
            duplicates.append(item_id)
        seen.add(item_id)
    if duplicates:
        raise ValueError(f"Duplicate {entity_name} ID(s): {', '.join(duplicates)}")
