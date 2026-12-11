"""Unit identity, pinned rule contract and explicit lifecycle/result destination."""

from dataclasses import dataclass

from arch.models.worker.computation import Computation


@dataclass(frozen=True, slots=True)
class Registration:
    computation: Computation
    reply_worker_id: str
    rules_schema: str
    rules_version: str
