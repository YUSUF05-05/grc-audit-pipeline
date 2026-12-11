"""Received result or lifecycle notification, with validated event decoding."""

from dataclasses import dataclass

from arch.models.message.delivery import Delivery
from arch.models.message.state import ComputationState


@dataclass(frozen=True, slots=True)
class Observation:
    delivery: Delivery
    state: ComputationState | None = None
