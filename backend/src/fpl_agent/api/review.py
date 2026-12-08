"""Review endpoints: open the review, check a Plan, edit it, approve it, and Apply it.

Approval records the Plan revision and Chip choice only. Apply is a separate explicit
confirmation; see fpl_agent.review.apply.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from fpl_agent.actions import ActionBusy
from fpl_agent.applier import ApplyError
from fpl_agent.fpl_client import FplApiError
from fpl_agent.plan import LocksClashError
from fpl_agent.review.apply import (
    ApplyConflict,
    ApplyService,
    ApprovalInvalid,
    fpl_unreadable_message,
)
from fpl_agent.review.service import (
    ChipError,
    EditError,
    NoSnapshotError,
    ReviewService,
    StalePlanError,
    UnknownPlanError,
)
from fpl_agent.snapshot import GameweekNotOpenError, StaleSnapshotError, not_open_message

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
    model_config = ConfigDict(extra="forbid")
    # The Chip's own confirmation. A Plan with a Chip is approved only with it; declining the
    # Chip is a Plan edit (`{"chip": null}`) that recalculates the Plan first.
    play_chip: bool = False


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    # The explicit Apply confirmation; nothing is written without it.
    confirm: bool = False
    # After a read-back that still differs: the check whose differences the owner reviewed.
    check_id: str | None = None


class PlanRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str


class ChecklistRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str
    done: list[int]


def _past_deadline(e: Exception) -> HTTPException:
    """Past a Deadline is not a failure: the client refreshes or retries."""
    assert isinstance(e, GameweekNotOpenError)
    return HTTPException(
        503,
        {
            "code": "gameweek_not_open",
            "gameweek": e.gameweek,
            "message": f"{not_open_message(e.gameweek)}, retrying.",
        },
    )


def _fpl_unreadable(e: Exception) -> HTTPException:
    return HTTPException(503, fpl_unreadable_message(e))


def _svc(request: Request) -> ReviewService:
    svc: ReviewService = request.app.state.review
    return svc


def _apply(request: Request) -> ApplyService:
    svc: ApplyService = request.app.state.apply
    return svc


def _conflict(e: ApplyConflict | ActionBusy) -> HTTPException:
    if isinstance(e, ApprovalInvalid):
        return HTTPException(409, {"reasons": e.reasons})
    return HTTPException(409, str(e))


@review_router.get("/review")
def open_review(request: Request) -> dict[str, Any]:
    try:
        return _svc(request).review()
    except GameweekNotOpenError as e:
        raise _past_deadline(e) from e
    except NoSnapshotError as e:
        raise HTTPException(503, str(e)) from e
    except (FplApiError, StaleSnapshotError) as e:
        raise _fpl_unreadable(e) from e
    except ApplyError as e:
        raise HTTPException(503, str(e)) from e
    except LocksClashError as e:
        raise HTTPException(409, {"clashing": e.clashing}) from e


@review_router.post("/review/revalidate")
def revalidate_review(request: Request) -> dict[str, Any]:
    try:
        return _svc(request).revalidate()
    except GameweekNotOpenError as e:
        raise _past_deadline(e) from e
    except NoSnapshotError as e:
        raise HTTPException(503, str(e)) from e
    except (FplApiError, StaleSnapshotError) as e:
        raise _fpl_unreadable(e) from e
    except ApplyError as e:
        raise HTTPException(503, str(e)) from e


@review_router.post("/plans/{plan_id}/check")
def check_plan(plan_id: str, request: Request) -> dict[str, Any]:
    try:
        return _apply(request).check_plan(plan_id)
    except GameweekNotOpenError as e:
        raise _past_deadline(e) from e
    except UnknownPlanError as e:
        raise HTTPException(404, "unknown plan") from e
    except NoSnapshotError as e:
        raise HTTPException(503, str(e)) from e
    except (FplApiError, StaleSnapshotError) as e:
        raise _fpl_unreadable(e) from e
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
        return _apply(request).change_plan(plan_id, lambda: _edit(request, plan_id, body, swap))
    except UnknownPlanError as e:
        raise HTTPException(404, "unknown plan") from e
    except EditError as e:
        raise HTTPException(422, str(e)) from e
    except ApplyConflict as e:
        raise _conflict(e) from e


def _edit(
    request: Request, plan_id: str, body: EditRequest, swap: tuple[int, int] | None
) -> dict[str, Any]:
    if "chip" in body.model_fields_set:
        if body.model_fields_set - {"chip", "confirm_discard"}:
            raise EditError("chip choice must be the only edit")
        return _svc(request).choose_chip(plan_id, body.chip, confirm_discard=body.confirm_discard)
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


@review_router.post("/plans/{plan_id}/approve")
def approve_plan(
    plan_id: str, request: Request, body: ApproveRequest | None = None
) -> dict[str, Any]:
    """Record Approval of this Plan revision and Chip choice. Nothing is written to FPL."""
    try:
        return _apply(request).approve(plan_id, play_chip=body.play_chip if body else False)
    except ActionBusy as e:
        raise _conflict(e) from e
    except UnknownPlanError as e:
        raise HTTPException(404, "unknown plan") from e
    except ChipError as e:
        raise HTTPException(422, str(e)) from e
    except StalePlanError as e:
        raise HTTPException(409, {"reasons": e.reasons}) from e
    except ApplyConflict as e:
        raise _conflict(e) from e
    except NoSnapshotError as e:
        raise HTTPException(503, str(e)) from e
    except (FplApiError, StaleSnapshotError) as e:
        raise _fpl_unreadable(e) from e
    except ApplyError as e:
        raise HTTPException(503, str(e)) from e


@review_router.get("/apply")
def apply_state(request: Request) -> dict[str, Any]:
    """The Apply stage for the approved Plan. An interrupted write is read back first."""
    state = _apply(request).state()
    if state is None:
        raise HTTPException(404, "no approved Plan")
    return state


@review_router.post("/apply/recheck")
def apply_recheck(body: PlanRef, request: Request) -> dict[str, Any]:
    """The live check before Apply: what changed on FPL since Approval. Never writes."""
    try:
        return _apply(request).recheck(body.plan_id)
    except ApplyConflict as e:
        raise _conflict(e) from e
    except (FplApiError, StaleSnapshotError) as e:
        raise _fpl_unreadable(e) from e
    except (NoSnapshotError, ApplyError) as e:
        raise HTTPException(503, str(e)) from e


@review_router.post("/apply/check")
def apply_check(body: PlanRef, request: Request) -> dict[str, Any]:
    """Read the FPL team back and compare it with the approved Plan. Never writes."""
    try:
        return _apply(request).check(body.plan_id)
    except (ApplyConflict, ActionBusy) as e:
        raise _conflict(e) from e


@review_router.post("/apply/confirm")
def apply_confirm(body: ApplyRequest, request: Request) -> dict[str, Any]:
    """The separate, explicit confirmation that writes the approved Plan to FPL."""
    if not body.confirm:
        raise HTTPException(422, "Apply needs an explicit confirmation")
    try:
        return _apply(request).confirm(body.plan_id, check_id=body.check_id)
    except (ApplyConflict, ActionBusy) as e:
        raise _conflict(e) from e
    except (FplApiError, StaleSnapshotError) as e:
        raise _fpl_unreadable(e) from e
    except (NoSnapshotError, ApplyError) as e:
        raise HTTPException(503, str(e)) from e


@review_router.put("/apply/checklist")
def apply_checklist(body: ChecklistRequest, request: Request) -> dict[str, Any]:
    try:
        return _apply(request).save_checklist(body.plan_id, body.done)
    except ApplyConflict as e:
        raise _conflict(e) from e
