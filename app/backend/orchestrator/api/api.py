"""Translate API reads into operations for the database worker."""

from model.src.stream import Request


class API:
    def handle(self, request: Request) -> Request:
        if request.operation in ("get_status", "get_result"):
            return Request(
                request.request_id, request.job_id, "orchestrator", "orchestrator",
                operation=request.operation, action="process",
            )
        return Request(
            request.request_id, request.job_id, "orchestrator", request.src,
            kind="error", code="unsupported_operation", message="Unknown API operation.",
        )
