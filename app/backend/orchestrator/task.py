"""Run the orchestrator in its own process."""

from collections.abc import Callable
from signal import SIG_IGN, SIGINT, signal

from .control import Control


def run(build: Callable[[], Control]) -> None:
    signal(SIGINT, SIG_IGN)
    control = build()
    control.run()
