"""Local HTTP API (FastAPI). Other tickets add their routers in `create_app`."""

from fpl_agent.api.app import create_app

__all__ = ["create_app"]
