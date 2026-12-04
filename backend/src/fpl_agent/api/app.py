"""The FastAPI app. Localhost only: other Host headers are refused (also blocks DNS rebinding)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from fpl_agent.api.retro import retro_router
from fpl_agent.api.review import review_router
from fpl_agent.retro import RetrospectiveService, team_id
from fpl_agent.review.service import ReviewService
from fpl_agent.telemetry import setup_tracing
from fpl_agent.workflow.api import workflow_router
from fpl_agent.workflow.service import WorkflowService

LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]", "testserver"]
FRONTEND_DIST = Path(__file__).resolve().parents[4] / "frontend" / "dist"


class SpaFiles(StaticFiles):
    """The built page; an unknown path that is not an API call gets index.html (client routes)."""

    async def get_response(self, path: str, scope: Any) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code != 404 or path.startswith("api/"):
                raise
            return await super().get_response("index.html", scope)


def create_app(
    data_dir: Path,
    *,
    fallbacks: list[str] | None = None,
    frontend_dist: Path | None = FRONTEND_DIST,
) -> FastAPI:
    provider = setup_tracing()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            provider.shutdown()

    app = FastAPI(title="FPL Agent", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)
    workflow = WorkflowService(Path(data_dir), tracer=provider.get_tracer("fpl_agent"))
    # the review's Plan follows the owner's Preferences, as the latest Run interpreted them
    static = list(fallbacks or [])
    app.state.review = ReviewService(
        Path(data_dir),
        rules=workflow.current_rules,
        fallbacks=lambda: static + workflow.fallbacks_used(),
    )
    app.include_router(review_router, prefix="/api")
    app.state.workflow = workflow
    app.state.retrospectives = RetrospectiveService(
        Path(data_dir), router_factory=workflow.router_factory
    )
    try:
        team_id(Path(data_dir))
    except ValueError:
        pass
    else:
        app.state.retrospectives.start_auto()
        app.router.on_shutdown.append(app.state.retrospectives.stop_auto)
    app.state.workflow.resume_unfinished()  # a Run cut off by a restart carries on
    app.state.workflow.continue_overdue_swipes(datetime.now(UTC))
    app.include_router(workflow_router, prefix="/api")
    app.include_router(retro_router, prefix="/api")
    if frontend_dist is not None and frontend_dist.is_dir():
        app.mount("/", SpaFiles(directory=frontend_dist, html=True), name="frontend")
    return app
