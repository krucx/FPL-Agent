"""Review endpoints: open the review, check a Plan, edit it, approve it."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from fpl_agent.applier import ApplyError
from fpl_agent.plan import LocksClashError
from fpl_agent.review.service import (
    ChipError,
    EditError,
    NoSnapshotError,
    ReviewService,
    SnapshotExpiredError,
    StalePlanError,
    UnknownPlanError,
)
from fpl_agent.snapshot import GameweekNotOpenError, not_open_message

review_router = APIRouter()


class EditRequest(BaseModel):
    swap: dict[str, int] | None = None
    lineup: dict[str, int] | None = None
    bench: list[int] | None = None
    transfer: dict[str, int] | None = None
    captain: int | None = None
    vice_captain: int | None = None
    chip: str | None = None
    confirm_discard: bool = False
    reset: bool = False
    undo: bool = False


class ApproveRequest(BaseModel):
    # The separate chip confirmation; without it no chip is played.
    play_chip: bool = False


def _past_deadline(e: Exception) -> HTTPException:
    """Past a Deadline is not a failure: the client refreshes or retries."""
    if isinstance(e, SnapshotExpiredError):
        return HTTPException(
            409,
            {
                "code": "snapshot_expired",
                "gameweek_in_play": e.in_play,
                "gameweek": e.target,
                "message": e.message,
            },
        )
    assert isinstance(e, GameweekNotOpenError)
    return HTTPException(
        503,
        {
            "code": "gameweek_not_open",
            "gameweek": e.gameweek,
            "message": f"{not_open_message(e.gameweek)}, retrying.",
        },
    )


def _svc(request: Request) -> ReviewService:
    svc: ReviewService = request.app.state.review
    return svc


@review_router.get("/review")
def open_review(request: Request) -> dict[str, Any]:
    try:
        return _svc(request).review()
    except (SnapshotExpiredError, GameweekNotOpenError) as e:
        raise _past_deadline(e) from e
    except NoSnapshotError as e:
        raise HTTPException(503, str(e)) from e
    except ApplyError as e:
        raise HTTPException(503, str(e)) from e
    except LocksClashError as e:
        raise HTTPException(409, {"clashing": e.clashing}) from e


@review_router.post("/review/revalidate")
def revalidate_review(request: Request) -> dict[str, Any]:
    try:
        return _svc(request).revalidate()
    except (SnapshotExpiredError, GameweekNotOpenError) as e:
        raise _past_deadline(e) from e
    except NoSnapshotError as e:
        raise HTTPException(503, str(e)) from e
    except ApplyError as e:
        raise HTTPException(503, str(e)) from e


@review_router.post("/plans/{plan_id}/check")
def check_plan(plan_id: str, request: Request) -> dict[str, Any]:
    try:
        return _svc(request).check_and_refresh(plan_id)
    except (SnapshotExpiredError, GameweekNotOpenError) as e:
        raise _past_deadline(e) from e
    except UnknownPlanError as e:
        raise HTTPException(404, "unknown plan") from e
    except NoSnapshotError as e:
        raise HTTPException(503, str(e)) from e
    except ApplyError as e:
        raise HTTPException(503, str(e)) from e
    except LocksClashError as e:
        raise HTTPException(409, {"clashing": e.clashing}) from e


@review_router.post("/plans/{plan_id}/edit")
def edit_plan(plan_id: str, body: EditRequest, request: Request) -> dict[str, Any]:
    swap = None
    if body.swap is not None:
        if set(body.swap) != {"out", "in"}:
            raise HTTPException(422, "swap needs out and in")
        swap = (body.swap["out"], body.swap["in"])
    try:
        if "chip" in body.model_fields_set:
            if body.model_fields_set - {"chip", "confirm_discard"}:
                raise EditError("chip choice must be the only edit")
            return _svc(request).choose_chip(
                plan_id, body.chip, confirm_discard=body.confirm_discard
            )
        if body.swap is None:
            edits = {
                k: v
                for k, v in body.model_dump(exclude_none=True).items()
                if k not in {"swap", "confirm_discard"} and (v is not False)
            }
            if len(edits) != 1:
                raise EditError("make exactly one edit at a time")
            return _svc(request).manual_edit(plan_id, edits)
        return _svc(request).edit(
            plan_id, swap=swap, captain=body.captain, vice_captain=body.vice_captain
        )
    except UnknownPlanError as e:
        raise HTTPException(404, "unknown plan") from e
    except EditError as e:
        raise HTTPException(422, str(e)) from e


@review_router.post("/plans/{plan_id}/approve")
def approve_plan(
    plan_id: str, request: Request, body: ApproveRequest | None = None
) -> dict[str, Any]:
    try:
        result = _svc(request).approve(plan_id, play_chip=body.play_chip if body else False)
        workflow = getattr(request.app.state, "workflow", None)
        if workflow is not None:
            workflow.mark_gameweek_approved(result["gameweek"])
        return result
    except UnknownPlanError as e:
        raise HTTPException(404, "unknown plan") from e
    except ChipError as e:
        raise HTTPException(422, str(e)) from e
    except StalePlanError as e:
        raise HTTPException(409, {"reasons": e.reasons}) from e
    except NoSnapshotError as e:
        raise HTTPException(503, str(e)) from e
