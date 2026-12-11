"""common / validation: shared types with no infrastructure access."""

from __future__ import annotations




def _ensure_unique_ids(ids: list[str], entity_name: str) -> None:
    """Raise ValueError if any identifier is duplicated within an entity collection."""
    seen: set[str] = set()
    duplicates: list[str] = []
    for item_id in ids:
        if item_id in seen and item_id not in duplicates:
            duplicates.append(item_id)
        seen.add(item_id)
    if duplicates:
        raise ValueError(f"Duplicate {entity_name} ID(s): {', '.join(duplicates)}")
