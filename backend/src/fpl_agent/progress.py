"""Weighted progress stages for long-running owner-visible work."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class ProgressStage:
    name: str
    weight: int
    context: str


# Weights are estimates of work share, not elapsed time. Keep them summing to 100.
RUN_STAGES = (
    ProgressStage("fetch data", 20, "Getting the latest FPL data and your team."),
    ProgressStage("project", 20, "Working out expected points across your horizon."),
    ProgressStage("optimise", 25, "Finding the best legal team changes."),
    ProgressStage("chips", 10, "Checking whether a Chip fits this Gameweek."),
    ProgressStage("explain", 15, "Writing a clear reason for the proposed Plan."),
    ProgressStage("grounding check", 10, "Checking every claim against the Snapshot."),
)

RETROSPECTIVE_STAGES = (
    ProgressStage("fetch results", 35, "Getting the final scores and your decisions."),
    ProgressStage("compare", 40, "Comparing the Plan with what happened."),
    ProgressStage("explain", 15, "Preparing grounded retrospective notes."),
    ProgressStage("save lessons", 10, "Saving this review and its Lessons."),
)

IMAGE_WARMUP_STAGE = ProgressStage(
    "image warm-up", 100, "Preparing player photos and club badges in the background."
)

RUN_STAGE_BY_NODE = {
    "fetch": "fetch data",
    "interpret": "project",
    "project": "project",
    "lessons": "project",
    "shortlist": "project",
    "optimise": "optimise",
    "chips": "chips",
    "explain": "explain",
}


def stage_context(name: str) -> str:
    return next(stage.context for stage in RUN_STAGES if stage.name == name)


def completed_percent(completed: Iterable[str]) -> int:
    """Return percentage from completed stage weights; never infer progress from time."""
    names = set(completed)
    return min(99, sum(stage.weight for stage in RUN_STAGES if stage.name in names))


def run_progress(stage: str, percent: int, *, state: str = "running") -> dict[str, object]:
    """A serializable progress snapshot for the existing Run status response."""
    return {
        "stage": stage,
        "context": stage_context(stage),
        "percent": min(100, max(0, percent)),
        "state": state,
    }


def progress_for(
    stages: tuple[ProgressStage, ...], stage: str, percent: int, *, state: str = "running"
) -> dict[str, object]:
    """Build progress for a job whose stage definitions live beside their weights."""
    current = next(item for item in stages if item.name == stage)
    return {
        "stage": stage,
        "context": current.context,
        "percent": min(100, max(0, percent)),
        "state": state,
    }
