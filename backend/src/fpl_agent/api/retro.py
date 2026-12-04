"""Retrospective and Lesson controls."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from fpl_agent.workflow.lessons import Lesson

retro_router = APIRouter()


@retro_router.get("/retrospectives")
def retrospectives(request: Request) -> dict[str, Any]:
    lessons = request.app.state.workflow.store.load_lessons()
    return {
        "retrospectives": request.app.state.retrospectives.list(),
        "lessons": [asdict(x) for x in lessons],
        "auto_error": request.app.state.retrospectives.auto_error(),
    }


@retro_router.post("/retrospectives/{gameweek}")
def run_retrospective(gameweek: int, request: Request) -> dict[str, Any]:
    try:
        return cast(dict[str, Any], request.app.state.retrospectives.run(gameweek))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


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
    return asdict(updated)
