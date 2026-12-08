"""Small, read-only progress views of the active Gameweek workflow."""

from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from fpl_agent.progress import (
    RETROSPECTIVE_STAGES,
    RUN_STAGE_BY_NODE,
    completed_percent,
    stage_context,
)
from fpl_agent.workflow.graph import NODES, RecommendationWorkflow, owner_wait
from fpl_agent.workflow.pause import (
    FPL_WAITS,
    LLM_SETUP,
    OWNER_WAITS,
    UNKNOWN,
    Pause,
    apply_pause,
)
from fpl_agent.workflow.stages import stage_view
from fpl_agent.workflow.store import Run

Status = Literal["running", "waiting", "failed", "succeeded"]


class Estimate(TypedDict):
    elapsed_s: float
    duration_s: float
    next_percent: int


class WorkflowProgress(TypedDict):
    run_id: str
    gameweek: int | None
    stage: str
    status: Status
    detail: str
    completed_tasks: list[str]
    attempt: int
    percent: int | None
    estimate: Estimate | None
    # Set while the Run is paused: why, and what unblocks it.
    pause: Pause | None
    # What was prepared in the background for the owner's next step, still current.
    ready_ahead: str | None


READY_AHEAD = {
    "shortlist": "Projections and the Shortlist are ready for your saved Strategy.",
    "plan": "The Plan's numbers for your Swipes so far are ready.",
    "review": "The Plan screen is ready.",
}


TASKS = {
    "fetch": "Fetched FPL data and team",
    "interpret": "Prepared Strategy rules",
    "project": "Calculated Projections",
    "lessons": "Checked saved Lessons",
    "shortlist": "Prepared Shortlist",
    "swipe": "Processed Swipes",
    "optimise": "Optimised the Plan",
    "chips": "Checked Chips",
    "explain": "Prepared and checked the explanation",
}
RETROSPECTIVE_TASKS = {
    "fetch results": "Fetched final results",
    "compare": "Compared outcomes",
    "explain": "Prepared review notes",
    "save lessons": "Saved Retrospective and Lessons",
}
RETROSPECTIVE_STATUS: dict[str, Status] = {"done": "succeeded", "failed": "failed"}


def retrospective_progress(run: dict[str, Any]) -> WorkflowProgress:
    status = RETROSPECTIVE_STATUS.get(run["status"], "running")
    progress = run["progress"]
    completed = []
    weight = 0
    for task in RETROSPECTIVE_STAGES:
        weight += task.weight
        if weight > progress["percent"]:
            break
        completed.append(RETROSPECTIVE_TASKS[task.name])
    return {
        "run_id": run["job_id"],
        "gameweek": run["gameweek"],
        "stage": "Retrospective",
        "status": status,
        "detail": run.get("error") or progress["context"],
        "completed_tasks": completed,
        "attempt": run["attempt"],
        "percent": 100 if status == "succeeded" else None,
        "estimate": None,
        "pause": None,
        "ready_ahead": None,
    }


def recommendation_progress(
    workflow: RecommendationWorkflow, run: Run, *, writing: bool = False
) -> WorkflowProgress | None:
    checkpoint = workflow.graph.get_state({"configurable": {"thread_id": run.run_id}})
    if not checkpoint.values:
        return None  # History can outlive the active checkpoint.
    values = checkpoint.values
    apply = values.get("apply_checkpoint")
    pause: Pause | None = None
    live = run.progress
    pending = next(iter(checkpoint.next), None)
    stage, stages = stage_view(values, finished=pending is None)
    failure = values.get("failure") or run.failure
    node = pending or live.get("node", "fetch")
    status: Status = "running"
    if stage == "plan" and pending == "swipe" and live.get("node") == "optimise":
        node = "optimise"
    detail = stage_context(RUN_STAGE_BY_NODE.get(node, "optimise"))
    if node in ("prior_retrospective", "strategy_review"):
        detail = "Preparing the Strategy review."
    if node == live.get("node"):
        detail = live.get("context", detail).removeprefix("Retrying. ")
    if failure or run.status == "failed":
        status = "failed"
        if failure:
            if failure.get("stage") in NODES:
                node = failure["stage"]
            detail = failure["message"]
    elif apply and apply["phase"] == "before_write":
        if writing:
            detail = "Writing to FPL, then reading it back."
        else:
            pause = apply_pause(apply)
    elif values.get("waiting_for_llm_setup"):
        pause = LLM_SETUP
    elif values.get("waiting_for_fpl"):
        pause = FPL_WAITS[values["waiting_for_fpl"]]
    elif stages[stage] == "waiting":
        pause = OWNER_WAITS[stage]
    elif run.status == "paused" and not owner_wait(values):
        pause = UNKNOWN
    elif stages["plan"] == "done":
        status, detail = "succeeded", "Plan ready for review."
    label = "Prior Retrospective" if stage == "prior_retrospective" else stage.capitalize()
    if pause:
        status, detail = "waiting", f"Nothing is running. {pause['reason']}"
    if node == "fetch" and status in ("running", "failed"):
        label = "Data"
    if apply and apply["phase"] == "before_write":
        label = "Apply"

    completed = len(NODES) if status == "succeeded" else NODES.index(node) if node in NODES else 0
    percent = 100 if status == "succeeded" else None
    estimate: Estimate | None = None
    if status == "running" and node == "optimise" and live.get("estimated_duration_s"):
        started = datetime.fromisoformat(live["task_started_at"])
        work = ("fetch data", "project")
        percent = completed_percent(work)
        estimate = {
            "elapsed_s": max(0.0, (datetime.now(UTC) - started).total_seconds()),
            "duration_s": live["estimated_duration_s"],
            "next_percent": completed_percent((*work, "optimise")),
        }
    return {
        "run_id": run.run_id,
        "gameweek": values.get("gameweek") or run.gameweek,
        "stage": label,
        "status": status,
        "detail": detail,
        "completed_tasks": [TASKS[task] for task in NODES[:completed] if task in TASKS],
        "attempt": live.get("attempt", 1),
        "percent": percent,
        "estimate": estimate,
        "pause": pause,
        # Nothing is claimed ready while the Run works or after it fails.
        "ready_ahead": None
        if status not in ("waiting", "succeeded")
        else " ".join(READY_AHEAD[kind] for kind in workflow.ahead.ready(run.run_id)) or None,
    }
