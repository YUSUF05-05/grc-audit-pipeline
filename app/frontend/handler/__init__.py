"""Public Python Handler bridge."""

from threading import Thread

from .handler import create_router
from .worker import Handler


def start(handler: Handler) -> Thread:
    """Run the Handler loop on a thread owned by the frontend process."""
    thread = Thread(target=handler.run, name="Handler", daemon=True)
    thread.start()
    return thread


__all__ = ("Handler", "create_router", "start")
