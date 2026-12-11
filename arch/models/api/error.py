"""Structured API error data; no HTTP status or backend exception behavior."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class APIError:
    code: str
    message: str
    request_id: str | None = None
    correlation_id: str | None = None
    retryable: bool = False
