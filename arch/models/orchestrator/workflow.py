"""Immutable definition selected by the operation registry, not by the client."""

from dataclasses import dataclass

from arch.models.orchestrator.phase import Phase


@dataclass(frozen=True, slots=True)
class Workflow:
    id: str
    version: str
    operation: str
    phases: tuple[Phase, ...]
    outputs: tuple[str, ...]
