"""datasets / provider: shared types with no infrastructure access."""

from __future__ import annotations

from backend.contracts.datasets.models.reference import DatasetReference
from backend.contracts.datasets.models.snapshot import DatasetSnapshot
from typing import Protocol
from typing import TypeVar


RulesT = TypeVar("RulesT")


class DatasetProvider(Protocol):
    """Implementations validate hashes and resource schemas when loading.

    `get_rules` resolves a module's resource group into the requested typed view;
    the provider, not the computation module, performs storage access.
    """

    def resolve(self, dataset: DatasetReference) -> DatasetSnapshot: ...

    def get_rules(
        self,
        snapshot: DatasetSnapshot,
        resource_ids: tuple[str, ...],
        rules_type: type[RulesT],
    ) -> RulesT: ...
