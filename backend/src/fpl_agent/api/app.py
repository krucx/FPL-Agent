"""The FastAPI app. Localhost only: other Host headers are refused (also blocks DNS rebinding)."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from fpl_agent.api.review import review_router
from fpl_agent.review.service import ReviewService

LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]", "testserver"]
FRONTEND_DIST = Path(__file__).resolve().parents[4] / "frontend" / "dist"


def create_app(
    data_dir: Path,
    *,
    fallbacks: list[str] | None = None,
    frontend_dist: Path | None = FRONTEND_DIST,
) -> FastAPI:
    app = FastAPI(title="FPL Agent", docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)
    app.state.review = ReviewService(Path(data_dir), fallbacks=fallbacks)
    app.include_router(review_router, prefix="/api")
    if frontend_dist is not None and frontend_dist.is_dir():
        app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
    return app
