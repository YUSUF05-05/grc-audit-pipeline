"""Apply one received result/state notification to a workflow execution."""

from dataclasses import dataclass

from arch.models.orchestrator.observation import Observation


@dataclass(frozen=True, slots=True)
class Observe:
    command_id: str
    request_id: str
    correlation_id: str
    observation: Observation
