"""Retrospective and Lesson controls."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from fpl_agent.applier import InvalidGrant
from fpl_agent.fpl_client import FplApiError
from fpl_agent.retro import GameweekNotFinishedError, NoChoicesError
from fpl_agent.workflow.lessons import Lesson

retro_router = APIRouter()


@retro_router.get("/retrospectives")
def retrospectives(request: Request) -> dict[str, Any]:
    store = request.app.state.workflow.store
    lessons = store.load_lessons()
    return {
        "retrospectives": request.app.state.retrospectives.list(),
        "lessons": [asdict(x) for x in lessons],
        "lessons_enabled": store.get_setting("lessons_enabled", all(x.enabled for x in lessons)),
        "auto_error": request.app.state.retrospectives.auto_error(),
    }


@retro_router.get("/retrospectives/season-actuals")
def retrospective_season_actuals(request: Request) -> list[dict[str, int]]:
    try:
        return cast(list[dict[str, int]], request.app.state.retrospectives.season_actuals())
    except (FplApiError, InvalidGrant, ValueError) as e:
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
    lessons = store.load_lessons()
    lesson = next((x for x in lessons if x.id == lesson_id), None)
    if lesson is None:
        raise HTTPException(404, "unknown Lesson")
    updated = Lesson(**{**asdict(lesson), "enabled": body.enabled})
    store.save_lesson(updated)
    store.set_setting("lessons_enabled", all(x.enabled for x in store.load_lessons()))
    request.app.state.workflow.prepare_ahead()
    return asdict(updated)
