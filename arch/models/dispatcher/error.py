"""Dispatcher rejection, separate from computation and storage errors."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DispatchError:
    code: str
    message: str
    retryable: bool = False
