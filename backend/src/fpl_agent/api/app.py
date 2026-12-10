"""The FastAPI app. Localhost only: other Host headers are refused (also blocks DNS rebinding)."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from fpl_agent.actions import KINDS, ActionTracker, ActionView
from fpl_agent.api.performance import performance_router
from fpl_agent.api.retro import retro_router
from fpl_agent.api.review import review_router
from fpl_agent.api.settings import settings_router
from fpl_agent.applier import (
    CommunityTransferWriter,
    FplAccountReader,
    MissingCredentials,
    PlanApplier,
    configured_team_id_override,
    cross_check_used_chips,
    default_token_store,
)
from fpl_agent.chips import UsedChip, load_used_chips
from fpl_agent.image_cache import ImageCache
from fpl_agent.plan import Team
from fpl_agent.progress import IMAGE_WARMUP_STAGE, progress_for
from fpl_agent.retro import RetrospectiveService
from fpl_agent.review.apply import ApplyService
from fpl_agent.review.service import ReviewService, load_team
from fpl_agent.run_data import Account, read_signed_account
from fpl_agent.schedule import REVIEW_URL, Scheduler
from fpl_agent.single_flight import SingleFlight
from fpl_agent.telemetry import metrics_text, setup_tracing, shutdown_metrics
from fpl_agent.workflow.api import workflow_router
from fpl_agent.workflow.graph import (
    FplSnapshots,
    SnapshotSource,
    TeamSource,
    live_priors,
    live_snapshot,
)
from fpl_agent.workflow.service import WorkflowService, default_router_factory
from fpl_agent.workflow.store import AgentStore

LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]", "testserver"]
FRONTEND_DIST = Path(
    os.getenv("FPL_FRONTEND_DIST") or Path(__file__).resolve().parents[4] / "frontend" / "dist"
)


# Bodies smaller than this gain little from gzip; Run and player reads are far larger (#182).
GZIP_MINIMUM_BYTES = 1024
# Vite names every built script, style and font after its content hash.
IMMUTABLE = "public, max-age=31536000, immutable"


class SpaFiles(StaticFiles):
    """The built page; an unknown path that is not an API call gets index.html (client routes).

    Hashed build files are cached for good; the page itself is revalidated on each load, so a
    new build is picked up at once."""

    async def get_response(self, path: str, scope: Any) -> Response:
        try:
            response = await super().get_response(path, scope)
        except HTTPException as e:
            if e.status_code != 404 or path.startswith("api/"):
                raise
            response = await super().get_response("index.html", scope)
            path = "index.html"
        if response.status_code in (200, 304):
            hashed = path.startswith("assets/") and not path.endswith(".html")
            response.headers["Cache-Control"] = IMMUTABLE if hashed else "no-cache"
        return response


def create_app(
    data_dir: Path,
    *,
    fallbacks: list[str] | None = None,
    frontend_dist: Path | None = FRONTEND_DIST,
    schedule_enabled: bool = False,
    plan_applier: PlanApplier | None = None,
    account_reader: FplAccountReader | None = None,
    # Replaces the signed-in team a Run starts from (browser tests); None requires sign-in.
    run_team: TeamSource | None = None,
    fetch_snapshot: SnapshotSource | None = None,
    router_factory: Any | None = None,
    review_swipes: bool = True,
    retrospectives: RetrospectiveService | None = None,
    notify: Any | None = None,
    review_url: str = REVIEW_URL,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> FastAPI:
    provider = setup_tracing()
    extra_hosts = [h for h in os.getenv("FPL_ALLOWED_HOSTS", "").split(",") if h]
    image_cache = ImageCache(Path(data_dir))
    stop_warmup = threading.Event()
    scheduler: Scheduler | None = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        def warm_snapshots() -> None:
            last_seen: tuple[int, str] | None = None
            last_attempt = 0.0
            while not stop_warmup.is_set():
                try:
                    now = time.monotonic()
                    refresh_due = last_attempt == 0 or now - last_attempt >= 900
                    if refresh_due:
                        last_attempt = now
                        snap = _app.state.workflow.current_snapshot()
                        signature: tuple[int, str] | None = (
                            snap.gameweek,
                            snap.taken_at.isoformat(),
                        )
                    else:
                        snap = None
                        signature = last_seen
                    if stop_warmup.is_set():
                        return
                    if snap is not None and (signature != last_seen or refresh_due):
                        visible_players: list[int] = []
                        try:
                            review = _app.state.review.review()
                            visible_players.extend(
                                int(player["id"])
                                for player in review.get("plan", {}).get("xi", [])
                                + review.get("plan", {}).get("bench", [])
                            )
                            visible_players.extend(
                                int(player["id"]) for player in review.get("swap_candidates", [])
                            )
                        except Exception:
                            pass

                        _app.state.image_warm_progress = progress_for(
                            (IMAGE_WARMUP_STAGE,), "image warm-up", 0
                        )

                        def report(done: int, total: int) -> None:
                            percent = min(99, int(done * 100 / total)) if total else 99
                            _app.state.image_warm_progress = progress_for(
                                (IMAGE_WARMUP_STAGE,), "image warm-up", percent
                            )

                        image_cache.warm(
                            snap,
                            priority_players=visible_players,
                            progress=report,
                            stop=stop_warmup,
                        )
                        if stop_warmup.is_set():
                            return
                        _app.state.image_warm_progress = progress_for(
                            (IMAGE_WARMUP_STAGE,), "image warm-up", 100, state="complete"
                        )
                        last_seen = signature
                        last_attempt = time.monotonic()
                except Exception as error:
                    _app.state.image_warm_progress = {
                        **_app.state.image_warm_progress,
                        "state": "failed",
                    }
                    logging.getLogger("fpl_agent.images").warning(
                        "image warm-up failed (%s)", type(error).__name__
                    )
                stop_warmup.wait(2)

        _app.state.workflow.resume_unfinished()
        workers = [threading.Thread(target=warm_snapshots, name="fpl-image-warmup", daemon=True)]
        if scheduler is not None:
            workers.append(
                threading.Thread(
                    target=_scheduler_loop, args=(scheduler,), name="fpl-scheduler", daemon=True
                )
            )
        if _team_id_override() is not None or schedule_enabled:
            _app.state.retrospectives.start_auto()
        for worker in workers:
            worker.start()
        try:
            yield
        finally:
            stop_warmup.set()
            if scheduler is not None:
                scheduler.stopped.set()
            _app.state.retrospectives.stop_auto()
            for worker in workers:
                worker.join(timeout=1)
            provider.shutdown()
            shutdown_metrics()

    app = FastAPI(title="FPL Agent", docs_url=None, redoc_url=None, lifespan=lifespan)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS + extra_hosts)
    # Level 6 compresses JSON nearly as well as 9 at a fraction of the CPU. Images, already
    # compressed, are left alone by the middleware's default exclusions.
    app.add_middleware(GZipMiddleware, minimum_size=GZIP_MINIMUM_BYTES, compresslevel=6)
    snapshot_source = fetch_snapshot or (
        live_snapshot(
            tracer=provider.get_tracer("fpl_agent"),
            now=now,
            include_recent_minutes=lambda: bool(
                AgentStore(Path(data_dir) / "agent.db").get_setting(
                    "projection_minutes_from_starts", True
                )
            ),
        )
        if schedule_enabled
        else None
    )
    account_reader = account_reader or FplAccountReader(default_token_store())
    app.state.account_reader = account_reader
    app.state.data_dir = Path(data_dir)
    app.state.image_warm_progress = progress_for(
        (IMAGE_WARMUP_STAGE,), "image warm-up", 0, state="idle"
    )

    app.state.actions = ActionTracker(now=now)

    @app.get("/api/actions/{kind}")
    def action_progress(kind: str, response: Response) -> ActionView:
        """The latest long owner action of this kind and the step it is on (#175)."""
        response.headers["Cache-Control"] = "no-store"
        action = app.state.actions.get(kind) if kind in KINDS else None
        if action is None:
            raise HTTPException(404, "no such action has run")
        return cast(ActionView, action)

    @app.get("/api/images/warmup")
    def image_warmup_progress() -> dict[str, Any]:
        return cast(dict[str, Any], app.state.image_warm_progress)

    account_reads: SingleFlight[Account] = SingleFlight()

    def read_account() -> Account:
        return account_reads.run(
            "my-team", lambda: read_signed_account(account_reader, _team_id_override())
        )

    def fetch_used_chips() -> list[UsedChip] | None:
        try:
            signed_team = account_reader.my_team(_team_id_override())
        except MissingCredentials:
            return load_used_chips(Path(data_dir) / "team.json")
        except Exception:
            return None
        try:
            history = account_reader.manager_history_chips(signed_team.entry_id)
        except Exception:
            history = None
        return cross_check_used_chips(signed_team, history)

    tracer = provider.get_tracer("fpl_agent")
    router_factory = router_factory or default_router_factory(Path(data_dir), tracer=tracer)
    retrospectives = retrospectives or RetrospectiveService(
        Path(data_dir),
        entry_id=_team_id_override(),
        entry_id_provider=lambda: account_reader.my_team(_team_id_override()).entry_id,
        router_factory=router_factory,
    )
    workflow = WorkflowService(
        Path(data_dir),
        fetch_snapshot=snapshot_source,
        # A caller's own Snapshot (tests, replays) must not start reads of FPL.
        fetch_priors=live_priors(Path(data_dir) / "prior-cache")
        if fetch_snapshot is None
        else None,
        fetch_team=run_team,
        read_account=read_account,
        fetch_used_chips=fetch_used_chips,
        router_factory=router_factory,
        tracer=tracer,
        review_swipes=review_swipes,
        retrospectives=retrospectives,
        now=now,
    )
    # the review's Plan follows the owner's Preferences, as the latest Run interpreted them
    static = list(fallbacks or [])
    apply_settings = _load_apply_settings(Path(data_dir))
    applier = plan_applier or PlanApplier(
        account_reader,
        transfers_write_verified=apply_settings["transfers_write_verified"],
        transfer_writer=(
            CommunityTransferWriter(account_reader)
            if apply_settings["transfers_write_verified"]
            else None
        ),
        team_id_override=_team_id_override(),
        dry_run=apply_settings["dry_run"],
        tracer=provider.get_tracer("fpl_agent"),
    )
    app.state.applier = applier

    def fetch_account() -> tuple[Team, int | None, int | None, list[UsedChip] | None]:
        try:
            account = read_account()
        except MissingCredentials:
            team, captain, vice = load_team(Path(data_dir) / "team.json")
            return team, captain, vice, load_used_chips(Path(data_dir) / "team.json")
        return account.team, account.captain, account.vice_captain, account.used_chips

    squad_reads: SingleFlight[Team] = SingleFlight()

    def fetch_current_team() -> Team:
        # An Approval compares the squad alone: no Chip history read is needed.
        try:
            return squad_reads.run(
                "my-team",
                lambda: account_reader.my_team(_team_id_override()).as_review_team()[0],
            )
        except MissingCredentials:
            return load_team(Path(data_dir) / "team.json")[0]

    def latest_plan_key() -> str | None:
        # A Run recomputes its Plan after a revisited Strategy or Swipes: that is a new Plan,
        # so the review (and any owner edits to the old Plan) starts again.
        run = workflow.store.latest_run(projections=False)
        return f"{run.run_id}:{run.finished_at}" if run is not None else None

    app.state.review = ReviewService(
        Path(data_dir),
        rules=workflow.current_rules,
        fallbacks=lambda: static + workflow.fallbacks_used(),
        fetch_snapshot=snapshot_source,
        fetch_account=fetch_account,
        dry_run=apply_settings["dry_run"],
        transfers_write_verified=apply_settings["transfers_write_verified"],
        latest_run_id=latest_plan_key,
        fetch_team=fetch_current_team,
        fetch_live=(
            snapshot_source.live if isinstance(snapshot_source, FplSnapshots) else snapshot_source
        ),
        run_data=workflow.current_run_data,
        now=now,
    )
    workflow.prepare_review = app.state.review.prepare
    app.state.apply = ApplyService(
        Path(data_dir),
        review=app.state.review,
        checkpoints=workflow,
        applier=applier,
        now=now,
        actions=app.state.actions,
    )
    app.include_router(review_router, prefix="/api")
    app.include_router(settings_router, prefix="/api")
    app.state.workflow = workflow
    app.state.retrospectives = retrospectives
    app.include_router(workflow_router, prefix="/api")

    @app.get("/assets/{kind}/{image_code}.png")
    def cached_image(kind: str, image_code: str) -> Response:
        if kind not in {"players", "clubs"} or not re.fullmatch(r"[A-Za-z0-9]+", image_code):
            raise HTTPException(404, "image not found")
        content = image_cache.get(kind, image_code)
        if os.getenv("FPL_METRICS_ENABLED") == "1":
            from opentelemetry import metrics

            metrics.get_meter("fpl_agent.images").create_counter(
                "fpl_image_cache_requests_total"
            ).add(1, {"result": "hit" if content is not None else "miss", "kind": kind})
        if content is None:
            raise HTTPException(404, "image is not cached yet")
        return Response(
            content,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=604800"},
        )

    @app.get("/api/images/status")
    def image_status() -> dict[str, int]:
        return image_cache.counts(workflow.current_snapshot())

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
            notify=notify or _log_schedule_event,
            review_url=review_url,
            now=now,
            continue_overdue_swipes=workflow.continue_overdue_swipes,
        )
        app.state.scheduler = scheduler

    @app.get("/api/schedule")
    def schedule_status() -> dict[str, int | None]:
        return {
            "checked_gameweek": scheduler.checked_gameweek if scheduler else None,
            "missed_gameweek": scheduler.missed_gameweek() if scheduler else None,
        }

    app.include_router(retro_router, prefix="/api")
    app.include_router(performance_router, prefix="/api")
    if os.getenv("FPL_METRICS_ENABLED") == "1":

        @app.get("/metrics", include_in_schema=False)
        def metrics_endpoint() -> Response:
            return Response(metrics_text(), media_type="text/plain; version=0.0.4")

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
    while not scheduler.stopped.is_set():
        try:
            scheduler.tick()
        except Exception as e:
            # A later tick retries after transient OS or API errors.
            logging.getLogger("fpl_agent.schedule").error(
                "scheduler tick failed (%s)", type(e).__name__
            )
        scheduler.stopped.wait(60)


def _log_schedule_event(event: dict[str, Any]) -> None:
    log = logging.getLogger("fpl_agent.schedule")
    log.log(logging.WARNING if event["urgent"] else logging.INFO, "%s", event["title"])


def _team_id_override() -> int | None:
    return configured_team_id_override()


def _load_apply_settings(data_dir: Path) -> dict[str, bool]:
    path = data_dir / "apply-settings.json"
    settings = json.loads(path.read_text()) if path.exists() else {}
    defaults = {
        "dry_run": os.getenv("FPL_DRY_RUN", "1") != "0",
        "transfers_write_verified": False,
    }
    for key, default in defaults.items():
        value = settings.get(key, default)
        if not isinstance(value, bool):
            raise ValueError(f"apply-settings.json {key} must be true or false")
        defaults[key] = value
    return defaults
