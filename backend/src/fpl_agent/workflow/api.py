"""Workflow endpoints: read and save Preferences, start a Run on demand, read a Run."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from fpl_agent.shortlist import Reaction
from fpl_agent.workflow.preferences import Preferences, StrategyOverride
from fpl_agent.workflow.progress import (
    WorkflowProgress,
    recommendation_progress,
    retrospective_progress,
)
from fpl_agent.workflow.service import InvalidPreferences, RunInProgress, WorkflowService
from fpl_agent.workflow.store import Run, WorkflowNotification

workflow_router = APIRouter()


class SwipeItem(BaseModel):
    player_id: int
    kind: Literal["accept", "reject", "skip", "lock", "start", "no_preference"]


class SwipeBody(BaseModel):
    reactions: list[SwipeItem] = Field(default_factory=list)
    # Continuing with unreviewed cards needs the owner's acknowledgement.
    acknowledged: bool = False


class ContinueBody(BaseModel):
    acknowledged: bool = False


class PriorRetrospectiveBody(ContinueBody):
    action: Literal["reviewed", "bypass"]


@workflow_router.post("/runs/{run_id}/prior-retrospective")
def resolve_prior_retrospective(
    run_id: str, body: PriorRetrospectiveBody, request: Request
) -> dict[str, Any]:
    bypass = body.action == "bypass"
    if bypass and not body.acknowledged:
        raise HTTPException(409, "acknowledge continuing without the Retrospective")
    try:
        return _svc(request).resolve_prior_retrospective(run_id, bypass=bypass)
    except (ValueError, RunInProgress) as e:
        raise HTTPException(409, str(e)) from e


@workflow_router.put("/runs/{run_id}/swipes")
def save_swipes(run_id: str, body: SwipeBody, request: Request) -> dict[str, Any]:
    try:
        return _svc(request).save_swipes(
            run_id, [Reaction(r.player_id, r.kind) for r in body.reactions]
        )
    except (ValueError, RunInProgress) as e:
        raise HTTPException(409, str(e)) from e


@workflow_router.post("/runs/{run_id}/swipes")
def submit_swipes(run_id: str, body: SwipeBody, request: Request) -> dict[str, Any]:
    try:
        return _svc(request).submit_swipes(
            run_id,
            [Reaction(r.player_id, r.kind) for r in body.reactions],
            acknowledged=body.acknowledged,
        )
    except (ValueError, RunInProgress) as e:
        raise HTTPException(409, str(e)) from e


class StrategyBody(BaseModel):
    # None continues with the saved default; a value applies to this Gameweek only.
    override: StrategyOverride | None = None
    # True when the owner acknowledged continuing without reviewing Strategy.
    bypass: bool = False


@workflow_router.post("/runs/{run_id}/strategy")
def choose_strategy(run_id: str, body: StrategyBody, request: Request) -> dict[str, Any]:
    override = None if body.override is None else body.override.model_dump(mode="json")
    try:
        run = _svc(request).choose_strategy(run_id, override, bypass=body.bypass)
    except (ValueError, RunInProgress) as e:
        raise HTTPException(409, str(e)) from e
    _invalidate_review(request)
    return run


@workflow_router.post("/runs/{run_id}/expert-views/refresh", status_code=202)
def refresh_expert_views(run_id: str, request: Request) -> dict[str, Any]:
    """Search for expert advice again and rebuild the Shortlist (spec A1)."""
    try:
        run = _svc(request).refresh_expert_views(run_id)
    except (ValueError, RunInProgress) as e:
        raise HTTPException(409, str(e)) from e
    _invalidate_review(request)
    return run


def _invalidate_review(request: Request) -> None:
    review = getattr(request.app.state, "review", None)
    if review is not None:
        review.invalidate()


@workflow_router.post("/runs/{run_id}/continue")
def continue_run(run_id: str, request: Request, body: ContinueBody | None = None) -> dict[str, Any]:
    try:
        return _svc(request).continue_swipe(
            run_id, acknowledged=body is not None and body.acknowledged
        )
    except (ValueError, RunInProgress) as e:
        raise HTTPException(409, str(e)) from e


__all__ = ["WorkflowService", "workflow_router"]


def _svc(request: Request) -> WorkflowService:
    svc: WorkflowService = request.app.state.workflow
    return svc


def _progress(request: Request, run: Run | None) -> WorkflowProgress | None:
    if run is None:
        return None
    apply = getattr(request.app.state, "apply", None)
    writing = apply is not None and apply.writing
    return recommendation_progress(_svc(request).workflow, run, writing=writing)


@workflow_router.get("/workflow/notifications")
def workflow_notifications(request: Request, response: Response) -> list[WorkflowNotification]:
    response.headers["Cache-Control"] = "no-store"
    limit = 20
    service = _svc(request)
    notifications = service.store.run_notifications(limit=limit)
    run = service.store.latest_run()
    progress = _progress(request, run)
    if run and progress and (pause := progress["pause"]):
        # Derived like the progress card, so it goes away once the Run moves on.
        key = pause.get("notification_key", pause["action"]["stage"])
        notifications.append(
            {
                "id": f"run_paused:{run.run_id}:{key}",
                "kind": "run_paused",
                "gameweek": progress["gameweek"],
                "run_id": run.run_id,
                "occurred_at": service.workflow.paused_since(run),
                "stage": progress["stage"],
                "detail": progress["detail"],
                "pause": pause,
            }
        )
    retrospectives = getattr(request.app.state, "retrospectives", None)
    if retrospectives is not None:
        # The saved review is the notification source, including reviews generated
        # by the first poll on startup. There is no second write to lose or repeat.
        for report in retrospectives.list():
            if generated_at := report.get("generated_at"):
                gameweek = report["gameweek"]
                notifications.append(
                    {
                        "id": f"retrospective_ready:{gameweek}",
                        "kind": "retrospective_ready",
                        "gameweek": gameweek,
                        "run_id": None,
                        "occurred_at": generated_at,
                    }
                )
    return sorted(notifications, key=lambda item: item["occurred_at"], reverse=True)[:limit]


@workflow_router.get("/preferences")
def get_preferences(request: Request) -> dict[str, Any]:
    return _svc(request).preferences()


@workflow_router.put("/preferences")
def put_preferences(prefs: Preferences, request: Request) -> dict[str, Any]:
    try:
        return _svc(request).save_preferences(prefs)
    except InvalidPreferences as e:
        raise HTTPException(422, str(e)) from e


@workflow_router.get("/preferences/options")
def preference_options(request: Request) -> dict[str, Any]:
    return _svc(request).options()


@workflow_router.get("/players")
def players_index(request: Request) -> dict[str, Any]:
    return _svc(request).players_index()


@workflow_router.post("/runs", status_code=202)
def start_run(request: Request) -> dict[str, str]:
    try:
        run_id = _svc(request).start_run()
        review = getattr(request.app.state, "review", None)
        if review is not None:
            review.invalidate()
        return {"run_id": run_id}
    except RunInProgress as e:
        raise HTTPException(409, f"Run {e} is still in progress") from e


@workflow_router.get("/runs/latest")
def latest_run(request: Request) -> dict[str, Any]:
    run = _svc(request).latest_run()
    if run is None:
        raise HTTPException(404, "no Run yet")
    return run


@workflow_router.get("/workflow/progress")
def workflow_progress(request: Request, response: Response) -> list[WorkflowProgress]:
    response.headers["Cache-Control"] = "no-store"
    service = _svc(request)
    run = service.store.latest_run()
    progress = _progress(request, run)
    result = [progress] if progress else []
    retrospectives = getattr(request.app.state, "retrospectives", None)
    if retrospectives is not None:
        result.extend(retrospective_progress(run) for run in retrospectives.progress_runs())
    return result


@workflow_router.post("/runs/{run_id}/retry", status_code=202)
def retry_run(run_id: str, request: Request) -> dict[str, str]:
    try:
        _svc(request).retry_run(run_id)
        review = getattr(request.app.state, "review", None)
        if review is not None:
            review.invalidate()
    except (ValueError, RunInProgress) as e:
        raise HTTPException(409, str(e)) from e
    return {"run_id": run_id}


@workflow_router.get("/runs")
def run_history(request: Request, limit: int = 100) -> list[dict[str, Any]]:
    if not 1 <= limit <= 500:
        raise HTTPException(422, "limit must be between 1 and 500")
    runs = _svc(request).store.list_runs(limit=limit, projections=False)
    return [run.to_view() for run in runs]


@workflow_router.get("/metrics")
def run_metrics(request: Request) -> dict[str, Any]:
    return _svc(request).metrics_summary()


@workflow_router.get("/runs/{run_id}/player-dataset")
def get_player_dataset(run_id: str, request: Request) -> dict[str, Any]:
    """The Player dataset the Run's Shortlist was chosen from, for audit."""
    doc = _svc(request).store.load_player_dataset(run_id)
    if doc is None:
        raise HTTPException(404, "no Player dataset for this Run")
    return {"run_id": run_id, **doc}


@workflow_router.get("/runs/{run_id}")
def get_run(run_id: str, request: Request) -> dict[str, Any]:
    run = _svc(request).get_run(run_id)
    if run is None:
        raise HTTPException(404, "unknown Run")
    return run
