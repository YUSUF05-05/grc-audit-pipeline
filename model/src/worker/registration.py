"""Data supplied when a worker is registered with Supervisor."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Registration:
    name: str
    worker_type: str
    operations: tuple[str, ...]
    entrypoint: str
