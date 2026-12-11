"""Identity and assigned stream of a generic worker."""

from dataclasses import dataclass

from arch.models.stream.generic import Stream


@dataclass(frozen=True, slots=True)
class Worker:
    id: str
    stream: Stream
