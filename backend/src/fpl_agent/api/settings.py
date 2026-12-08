"""Settings API backed by the app's existing preference and runtime stores."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from fpl_agent.actions import ActionBusy, ActionTracker
from fpl_agent.llm.backends import ProviderStatus
from fpl_agent.llm.status import LABELS, subscription_status
from fpl_agent.workflow.service import DEFAULT_LLM_CONFIG

settings_router = APIRouter()


def _write_json(path: Path, value: dict[str, Any]) -> None:
    """Replace settings files atomically so concurrent readers never see truncation."""
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as temporary:
        json.dump(value, temporary, indent=2)
        temporary.write("\n")
        temporary_path = Path(temporary.name)
    os.replace(temporary_path, path)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reminder_minutes: int = Field(default=120, strict=True, ge=30, le=1440)
    backend_order: list[str] = Field(default_factory=lambda: ["claude", "codex"])
    call_cap: int = Field(default=12, strict=True, ge=1, le=50)
    retry_cap: int = Field(default=3, strict=True, ge=0, le=10)
    lessons_enabled: bool = True
    projection_minutes_from_starts: bool = True
    projection_team_strength: bool = False
    projection_strength_blend_weight: float = Field(default=0.5, ge=0.0, le=1.0)
    theme: str = "system"
    dry_run: bool = True
    confirm_live_writes: bool = False
    transfers_write_verified: bool = False
    fpl_signed_in: bool = False
    last_successful_fetch: str | None = None

    @field_validator("backend_order")
    @classmethod
    def validate_backend_order(cls, value: list[str]) -> list[str]:
        if (
            not value
            or len(value) != len(set(value))
            or any(x not in {"claude", "codex"} for x in value)
        ):
            raise ValueError("backend order must contain unique supported backends")
        return value

    @field_validator("theme")
    @classmethod
    def validate_theme(cls, value: str) -> str:
        if value not in {"light", "dark", "system"}:
            raise ValueError("theme must be light, dark or system")
        return value


def _settings(request: Request) -> Settings:
    app = request.app
    directory: Path = app.state.data_dir
    workflow = app.state.workflow
    apply = (
        json.loads((directory / "apply-settings.json").read_text())
        if (directory / "apply-settings.json").exists()
        else {}
    )
    llm = (
        json.loads((directory / "llm.json").read_text())
        if (directory / "llm.json").exists()
        else {}
    )
    scheduler = (
        json.loads((directory / "scheduler.json").read_text())
        if (directory / "scheduler.json").exists()
        else {}
    )
    lessons = workflow.store.load_lessons()
    lessons_enabled = workflow.store.get_setting("lessons_enabled", all(x.enabled for x in lessons))
    try:
        snap = workflow.current_snapshot()
        last_fetch = max(response.fetched_at for response in snap.responses.values()).isoformat()
    except (AttributeError, FileNotFoundError):
        last_fetch = None
    try:
        app.state.account_reader.store.get()
        signed_in = True
    except Exception:
        signed_in = False
    order = llm.get("backend_order", ["claude", "codex"])
    return Settings(
        reminder_minutes=scheduler.get("reminder_minutes", 120),
        backend_order=order,
        call_cap=llm.get("call_cap", 12),
        retry_cap=llm.get("retry_cap", 3),
        lessons_enabled=lessons_enabled,
        projection_minutes_from_starts=workflow.store.get_setting(
            "projection_minutes_from_starts", True
        ),
        projection_team_strength=workflow.store.get_setting("projection_team_strength", False),
        projection_strength_blend_weight=workflow.store.get_setting(
            "projection_strength_blend_weight", 0.5
        ),
        theme=workflow.store.get_setting("theme", "system"),
        dry_run=apply.get("dry_run", True),
        transfers_write_verified=apply.get("transfers_write_verified", False),
        fpl_signed_in=signed_in,
        last_successful_fetch=last_fetch,
    )


@settings_router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    return _settings(request).model_dump()


@settings_router.post("/settings/llm-status")
def check_llm_status(request: Request) -> dict[str, ProviderStatus]:
    actions: ActionTracker = request.app.state.actions
    try:
        with actions.track("llm-check", title="Checking subscriptions", total=2) as progress:
            progress.step("Asking Claude Code and Codex for a one-word reply…")
            return subscription_status(lambda name: progress.complete(f"Checked {LABELS[name]}"))
    except ActionBusy as e:
        raise HTTPException(409, str(e)) from e


@settings_router.put("/settings")
def put_settings(body: Settings, request: Request) -> dict[str, Any]:
    current = _settings(request)
    if (
        "transfers_write_verified" in body.model_fields_set
        and body.transfers_write_verified != current.transfers_write_verified
    ):
        raise HTTPException(422, "transfers_write_verified is read-only")
    if current.dry_run and not body.dry_run and not body.confirm_live_writes:
        raise HTTPException(409, "confirm_live_writes is required to disable dry-run")
    directory: Path = request.app.state.data_dir
    workflow = request.app.state.workflow
    scheduler_path = directory / "scheduler.json"
    scheduler = json.loads(scheduler_path.read_text()) if scheduler_path.exists() else {}
    scheduler["reminder_minutes"] = body.reminder_minutes
    _write_json(scheduler_path, scheduler)
    llm_path = directory / "llm.json"
    llm = (
        json.loads(llm_path.read_text())
        if llm_path.exists()
        else json.loads(json.dumps(DEFAULT_LLM_CONFIG))
    )
    llm["backend_order"] = body.backend_order
    for chain in llm.get("nodes", {}).values():
        by_provider = {item["provider"]: item for item in chain}
        chain[:] = [by_provider[name] for name in body.backend_order if name in by_provider]
    llm.update(call_cap=body.call_cap, retry_cap=body.retry_cap)
    _write_json(llm_path, llm)
    apply_path = directory / "apply-settings.json"
    apply = json.loads(apply_path.read_text()) if apply_path.exists() else {}
    apply["dry_run"] = body.dry_run
    _write_json(apply_path, apply)
    request.app.state.applier.dry_run = body.dry_run
    request.app.state.review._dry_run = body.dry_run
    workflow.store.set_setting("lessons_enabled", body.lessons_enabled)
    workflow.store.set_setting(
        "projection_minutes_from_starts", body.projection_minutes_from_starts
    )
    workflow.store.set_setting("projection_team_strength", body.projection_team_strength)
    workflow.store.set_setting(
        "projection_strength_blend_weight", body.projection_strength_blend_weight
    )
    for lesson in workflow.store.load_lessons():
        if lesson.enabled != body.lessons_enabled:
            workflow.store.save_lesson(replace(lesson, enabled=body.lessons_enabled))
    workflow.store.set_setting("theme", body.theme)
    if hasattr(request.app.state, "scheduler"):
        request.app.state.scheduler.reminder_minutes = body.reminder_minutes
    workflow.prepare_ahead()
    return _settings(request).model_dump()
