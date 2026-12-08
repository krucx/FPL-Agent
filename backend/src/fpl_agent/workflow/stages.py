"""Where a Recommendation Run stands in the Gameweek workflow, read from its checkpoint.

The Run summary carries `stage` (the stage that needs attention) and `stages` (one status
per stage), so the stage map and the progress display read one source of truth.

Statuses: pending (not reached), running (agent working), waiting (owner input needed),
done, bypassed (continued with acknowledgement, or by the Swipe cutoff), stale (an earlier
input changed; recomputed later in the Run), failed.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

StageId = Literal["data", "prior_retrospective", "strategy", "swipes", "plan"]
StageStatus = Literal["pending", "running", "waiting", "done", "bypassed", "stale", "failed"]
PASSED = ("done", "bypassed")
# How the owner left a review stage; empty before the stage is reached.
Review = Literal["", "waiting", "done", "bypassed"]


def stage_view(
    values: Mapping[str, Any], *, finished: bool
) -> tuple[StageId, dict[StageId, StageStatus]]:
    stale = set(values.get("stale") or ())
    status: dict[StageId, StageStatus] = {}
    status["data"] = "done" if values.get("snapshot_path") else "running"
    if values.get("waiting_for_sign_in") or values.get("waiting_for_fpl"):
        status["data"] = "waiting"
    strategy_review, swipes_review = _reviews(values)
    prior = values.get("prior_retrospective_review")
    if prior:
        status["prior_retrospective"] = _review(prior, status["data"])
    status["strategy"] = _review(strategy_review, status.get("prior_retrospective", status["data"]))
    status["swipes"] = "stale" if "swipes" in stale else _review(swipes_review, status["strategy"])
    if "plan" in stale:
        status["plan"] = "stale"
    elif finished and values.get("plan"):
        status["plan"] = "done"
    else:
        status["plan"] = "running" if status["swipes"] in PASSED else "pending"
    current: StageId = next((s for s in status if status[s] not in PASSED), "plan")
    if values.get("failure"):
        status[current] = "failed"
    return current, status


def _reviews(values: Mapping[str, Any]) -> tuple[Any, Any]:
    """How the owner left Strategy and Swipes.

    A checkpoint saved before these were recorded has neither field (a new Run writes them
    empty), so its Swipe wait or its Plan says how far it got: Strategy is behind it.
    """
    strategy, swipes = values.get("strategy_review"), values.get("swipes_review")
    waiting = values.get("waiting_for_swipes")
    if strategy is None and (swipes or waiting or values.get("plan")):
        return "done", swipes or ("waiting" if waiting else "done")
    return strategy, swipes


def _review(review: Any, previous: StageStatus) -> StageStatus:
    if review in ("waiting", "done", "bypassed"):
        return review  # type: ignore[no-any-return]
    return "running" if previous in PASSED else "pending"
