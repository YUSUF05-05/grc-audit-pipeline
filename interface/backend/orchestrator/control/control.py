"""Request submission from Handler to Orchestrator Control."""

from typing import Protocol

from model.src.stream import JSONValue, Request


class Control(Protocol):
    def submit(self, request: Request, payload: JSONValue = None) -> Request:
        """Return an acceptance once queued or an error if submission fails.

        Store any payload before publishing the request. The reply carries
        the original request ID.
        """
        ...
