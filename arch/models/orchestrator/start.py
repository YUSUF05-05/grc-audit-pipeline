"""Internal start command after API acceptance and workflow selection."""

from dataclasses import dataclass

from arch.models.message.data import Data
from arch.models.orchestrator.workflow import Workflow


@dataclass(frozen=True, slots=True)
class Start:
    command_id: str
    request_id: str
    correlation_id: str
    workflow: Workflow
    data: Data
