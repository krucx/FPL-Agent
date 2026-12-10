"""Retrospective and Lesson controls."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from fpl_agent.applier import ApplyError
from fpl_agent.fpl_client import FplApiError
from fpl_agent.retro import GameweekNotFinishedError, NoChoicesError

retro_router = APIRouter()


@retro_router.get("/retrospectives")
def retrospectives(request: Request) -> dict[str, Any]:
    store = request.app.state.workflow.store
    return {
        "retrospectives": request.app.state.retrospectives.list(),
        # One set for the whole app: each final Gameweek replaces it.
        "lessons": [asdict(x) for x in store.load_lessons()],
        "lessons_gameweek": max(store.load_lesson_evidence(), default=None),
        "lessons_enabled": store.get_setting("lessons_enabled", True),
        "auto_error": request.app.state.retrospectives.auto_error(),
    }


@retro_router.get("/retrospectives/season-actuals")
def retrospective_season_actuals(request: Request) -> list[dict[str, int]]:
    try:
        return cast(list[dict[str, int]], request.app.state.retrospectives.season_actuals())
    except (FplApiError, ApplyError, ValueError) as e:
        raise HTTPException(502, str(e)) from e


@retro_router.get("/retrospectives/{gameweek}")
def retrospective_status(gameweek: int, request: Request) -> dict[str, Any]:
    try:
        return cast(dict[str, Any], request.app.state.retrospectives.status(gameweek))
    except FplApiError as e:
        raise HTTPException(502, str(e)) from e


@retro_router.post("/retrospectives/{gameweek}/done")
def finish_retrospective(gameweek: int, request: Request) -> dict[str, Any]:
    try:
        return cast(dict[str, Any], request.app.state.retrospectives.mark_done(gameweek))
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e


@retro_router.post("/retrospectives/{gameweek}", status_code=202)
def run_retrospective(gameweek: int, request: Request) -> dict[str, Any]:
    try:
        service = request.app.state.retrospectives
        return {"job_id": service.start_run(gameweek)}
    except GameweekNotFinishedError as e:
        detail = {"code": "not_finished", "gameweek": e.gameweek, "message": e.message}
        raise HTTPException(409, detail) from e
    except NoChoicesError as e:
        raise HTTPException(409, {"code": "no_choices", "message": e.message}) from e
    except FplApiError as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@retro_router.get("/retrospective-jobs/{job_id}")
def retrospective_job(job_id: str, request: Request) -> dict[str, Any]:
    job = request.app.state.retrospectives.job_status(job_id)
    if job is None:
        raise HTTPException(404, "unknown Retrospective job")
    return cast(dict[str, Any], job)


class LessonToggle(BaseModel):
    enabled: bool


@retro_router.put("/lessons/{lesson_id}")
def toggle_lesson(lesson_id: str, body: LessonToggle, request: Request) -> dict[str, Any]:
    store = request.app.state.workflow.store
    updated = store.set_lesson_enabled(lesson_id, body.enabled)
    if updated is None:
        raise HTTPException(404, "unknown Lesson")
    request.app.state.workflow.prepare_ahead()
    return asdict(updated)
