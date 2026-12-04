"""The FastAPI app. Localhost only: other Host headers are refused (also blocks DNS rebinding)."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import AsyncIterator, Mapping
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
from fpl_agent.notifications import MacOSNotifier
from fpl_agent.retro import RetrospectiveService, team_id
from fpl_agent.review.service import ReviewService
from fpl_agent.schedule import REVIEW_URL, Scheduler
from fpl_agent.telemetry import setup_tracing
from fpl_agent.workflow.api import workflow_router
from fpl_agent.workflow.graph import SnapshotSource, live_snapshot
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
    schedule_enabled: bool = False,
    fetch_snapshot: SnapshotSource | None = None,
    notify: Any | None = None,
    review_url: str = REVIEW_URL,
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
    snapshot_source = fetch_snapshot or (
        live_snapshot(tracer=provider.get_tracer("fpl_agent")) if schedule_enabled else None
    )
    workflow = WorkflowService(
        Path(data_dir),
        fetch_snapshot=snapshot_source,
        tracer=provider.get_tracer("fpl_agent"),
    )
    # the review's Plan follows the owner's Preferences, as the latest Run interpreted them
    static = list(fallbacks or [])
    app.state.review = ReviewService(
        Path(data_dir),
        rules=workflow.current_rules,
        fallbacks=lambda: static + workflow.fallbacks_used(),
        fetch_snapshot=snapshot_source,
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
    if schedule_enabled:
        assert snapshot_source is not None
        scheduler = Scheduler(
            Path(data_dir),
            fetch_snapshot=snapshot_source,
            start_run=workflow.start_run,
            start_recheck=lambda rules: workflow.start_run(rules_override=dict(rules)),
            latest_run=workflow.latest_run,
            get_run=workflow.get_run,
            approved=lambda gw, plan: _is_approved(Path(data_dir), gw, plan),
            notify=notify or MacOSNotifier(),
            review_url=review_url,
            continue_overdue_swipes=workflow.continue_overdue_swipes,
        )
        app.state.scheduler = scheduler
        threading.Thread(target=_scheduler_loop, args=(scheduler,), daemon=True).start()
    app.include_router(retro_router, prefix="/api")
    if frontend_dist is not None and frontend_dist.is_dir():
        app.mount("/", SpaFiles(directory=frontend_dist, html=True), name="frontend")
    return app


def _is_approved(data_dir: Path, gameweek: int, plan: Mapping[str, Any] | None) -> bool:
    approvals = data_dir / "approvals.jsonl"
    if not approvals.exists():
        return False
    try:
        schedule = json.loads((data_dir / "schedule.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        schedule = {}
    state = schedule.get(str(gameweek), {})
    cutoff = (
        datetime.fromisoformat(state["recheck_completed_at"])
        if state.get("plan_changed") and state.get("recheck_completed_at")
        else None
    )
    for line in approvals.read_text().splitlines():
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if entry.get("gameweek") != gameweek:
            continue
        if cutoff is None:
            return True
        try:
            approved_at = datetime.fromisoformat(entry["approved_at"])
        except (KeyError, ValueError):
            continue
        if approved_at >= cutoff:
            return True
    return False


def _scheduler_loop(scheduler: Scheduler) -> None:
    while True:
        try:
            scheduler.tick()
        except Exception as e:
            # Keep the service alive; Scheduler emits owner-visible notifications for FPL and
            # Run failures. A later tick retries after transient OS or API errors.
            logging.getLogger("fpl_agent.schedule").error(
                "scheduler tick failed (%s)", type(e).__name__
            )
        time.sleep(60)
