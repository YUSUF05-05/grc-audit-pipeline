"""Shared queue message for requests and their replies."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Request:
    request_id: str
    job_id: str
    src: str
    dest: str
    kind: Literal["request", "accepted", "progress", "result", "error", "shutdown"] = "request"
    step: str | None = None
    operation: str | None = None
    action: Literal["process", "forward"] | None = None
    data_id: str | None = None
    worker_type: str | None = None
    phase: Literal["accepting", "processing", "submitting"] | None = None
    code: str | None = None
    message: str | None = None
