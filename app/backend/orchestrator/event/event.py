"""Prepare worker updates for the database worker."""

from model.src.stream import JSONValue, Request


class Event:
    def handle(self, reply: Request, payload: JSONValue = None) -> tuple[str, dict[str, JSONValue]]:
        if reply.kind == "progress":
            return "save_progress", {"step": reply.step, "worker_type": reply.worker_type, "phase": reply.phase}
        if reply.kind in ("result", "error"):
            return "save_result", {
                "kind": reply.kind, "code": reply.code, "message": reply.message, "payload": payload,
            }
        raise ValueError("Event expects progress or a final worker reply.")
