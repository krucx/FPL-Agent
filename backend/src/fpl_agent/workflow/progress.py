"""Small, read-only progress views of the active Gameweek workflow."""

from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from fpl_agent.progress import (
    RETROSPECTIVE_STAGES,
    RUN_STAGE_BY_NODE,
    completed_percent,
    stage_context,
)
from fpl_agent.workflow.graph import NODES, RecommendationWorkflow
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
WAIT_DETAILS = {
    "prior_retrospective": "Review the prior Retrospective or continue without it.",
    "strategy": "Review Strategy or continue with the saved Strategy.",
    "swipes": "Review the Shortlist or continue to Plan.",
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
    }


def recommendation_progress(workflow: RecommendationWorkflow, run: Run) -> WorkflowProgress | None:
    checkpoint = workflow.graph.get_state({"configurable": {"thread_id": run.run_id}})
    if not checkpoint.values:
        return None  # History can outlive the active checkpoint.
    values = checkpoint.values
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
    elif stages[stage] == "waiting":
        status, detail = "waiting", WAIT_DETAILS[stage]
    elif stages["plan"] == "done":
        status, detail = "succeeded", "Plan ready for review."
    if node == "fetch" and status in ("running", "failed"):
        stage = "data"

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
        "stage": "Prior Retrospective" if stage == "prior_retrospective" else stage.capitalize(),
        "status": status,
        "detail": detail,
        "completed_tasks": [TASKS[task] for task in NODES[:completed] if task in TASKS],
        "attempt": live.get("attempt", 1),
        "percent": percent,
        "estimate": estimate,
    }
