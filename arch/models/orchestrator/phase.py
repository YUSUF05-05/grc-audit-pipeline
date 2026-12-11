"""A configured processing phase, its input source, dependencies and rules."""

from dataclasses import dataclass

from arch.models.message.data import Data
from arch.models.orchestrator.policy import Policy
from arch.models.orchestrator.source import Source
from arch.models.worker.computation import Computation


@dataclass(frozen=True, slots=True)
class Phase:
    id: str
    unit: Computation
    source: Source
    rules: Data
    policy: Policy
    dependencies: tuple[str, ...] = ()
