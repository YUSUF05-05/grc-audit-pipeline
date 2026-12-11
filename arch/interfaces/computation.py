"""Processing hook supplied by a unit; independent of transport and orchestration."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Protocol, TypeVar

InputT = TypeVar("InputT", contravariant=True)
RulesT = TypeVar("RulesT", contravariant=True)
OutputT = TypeVar("OutputT", covariant=True)


class Processor(Protocol[InputT, RulesT, OutputT]):
    def process(self, input: InputT, rules: RulesT) -> OutputT | Awaitable[OutputT]: ...
