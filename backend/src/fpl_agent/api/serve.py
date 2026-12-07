"""ASGI factory used by the backend container."""

from pathlib import Path

from fastapi import FastAPI

from fpl_agent.api.app import create_app


def create_runtime_app() -> FastAPI:
    return create_app(Path("/data"), schedule_enabled=True, review_url="/")
