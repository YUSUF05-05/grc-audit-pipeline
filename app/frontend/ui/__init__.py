"""Serve the browser UI worker and its static dependencies."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles


def mount(server: FastAPI) -> None:
    server.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True), name="ui")


__all__ = ("mount",)
