"""Unit-provided serialization and content validation, including reference loading."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Protocol, TypeVar

from arch.models.message.data import Data
from arch.models.message.metadata import Metadata

ValueT = TypeVar("ValueT")


class Codec(Protocol):
    def decode(self, data: Data, expected: type[ValueT]) -> ValueT | Awaitable[ValueT]: ...

    def encode(self, value: object, metadata: Metadata) -> Data | Awaitable[Data]: ...
