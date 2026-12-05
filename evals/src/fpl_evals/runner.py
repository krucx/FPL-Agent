"""Replay and score one Gameweek using a history-only input bundle and the agent Router."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from inspect import signature
from typing import Any, Protocol

from fpl_agent.llm.prompts import load_prompt, prompt_identity
from fpl_agent.llm.router import LlmUnavailable, Router

from fpl_evals.scoring import ReplayScore, score_replay

DEFAULT_CALL_CAP = 40


@dataclass(frozen=True)
class HistoryReplay:
    """A compact projection of current-season FPL API history responses."""

    season_start_year: int
    current_season_start_year: int
    gameweek: int
    actual_points: dict[int, int]
    minutes_played: dict[int, int]
    source: str = "fpl-history"
    raw: dict[str, Any] = field(default_factory=dict)
    owner_override_points: int | None = None


@dataclass(frozen=True)
class ReplayObservation:
    plan: dict[str, Any]
    schema_valid: bool
    ungrounded_claims: int
    preference_adherence: float
    explanation: str = ""
    bench: tuple[int, ...] = ()
    chip_baseline_points: int | None = None
    owner_override_points: int | None = None
    judge_explanation_score: float | None = None
    preferences: dict[str, Any] = field(default_factory=dict)
    snapshot_context: str = ""


@dataclass(frozen=True)
class EvaluationResult:
    gameweek: int
    season_start_year: int
    prompt_name: str
    prompt_version: str
    model: str
    call_cap: int
    llm_calls: int
    score: ReplayScore
    preferences: dict[str, Any] = field(default_factory=dict)
    judge_status: str = "not_requested"
    judge_error: str | None = None
    call_records: list[dict[str, Any]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.score.schema_valid and self.score.ungrounded_claims == 0

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "passed": self.passed, "score": self.score.to_dict()}


class ReplayEngine(Protocol):
    def __call__(
        self, history: HistoryReplay, router: Router, *, prompt_version: str, dry_run: bool
    ) -> ReplayObservation: ...


class RouterFactory(Protocol):
    def __call__(self, *, model: str, call_cap: int) -> Router: ...


def run_evaluation(
    history: HistoryReplay,
    *,
    prompt_version: str,
    model: str,
    replay: ReplayEngine,
    router_factory: RouterFactory,
    call_cap: int = DEFAULT_CALL_CAP,
    prompt_name: str | None = None,
    judge: bool = False,
    judge_model: str | None = None,
) -> EvaluationResult:
    """Replay a past GW with a selected prompt/model while enforcing a per-session cap."""
    if history.source != "fpl-history":
        raise ValueError("evals accept only FPL history inputs; stored Snapshots are audit only")
    if history.season_start_year != history.current_season_start_year:
        raise ValueError("evals are limited to FPL's current season (ADR 0004)")
    if history.gameweek < 1:
        raise ValueError("Gameweek must be positive")
    if not prompt_version.strip() or not model.strip():
        raise ValueError("prompt version and model are required")
    if call_cap < 1:
        raise ValueError("call cap must be positive")
    if call_cap > DEFAULT_CALL_CAP:
        raise ValueError(f"call cap cannot exceed {DEFAULT_CALL_CAP}")
    factory_args = {"model": model, "call_cap": call_cap}
    if "judge_model" in signature(router_factory).parameters:
        factory_args["judge_model"] = judge_model
    router = router_factory(**factory_args)
    if router.config.call_cap > call_cap:
        raise ValueError("router call cap exceeds the requested eval session cap")
    observation = replay(history, router, prompt_version=prompt_version, dry_run=True)
    judge_score = observation.judge_explanation_score
    judge_status = "scored" if judge_score is not None else "not_requested"
    judge_error = None
    if judge and judge_score is None:
        if not observation.explanation:
            judge_status = "skipped_no_explanation"
        elif "eval_judge" not in router.config.nodes:
            judge_status = "skipped_no_router_node"
        else:
            judge_status = "unavailable"
    if (
        judge
        and judge_score is None
        and observation.explanation
        and "eval_judge" in router.config.nodes
    ):
        try:
            name, version = prompt_identity("eval-judge", "v1")
            judge_prompt = load_prompt(name, version)
            user_prompt, system_prompt = judge_prompt.render(
                {
                    "explanation": observation.explanation,
                    "snapshot": observation.snapshot_context,
                    "owner_strategy": json.dumps(observation.preferences, sort_keys=True),
                }
            )
            judged = router.call(
                "eval_judge",
                user_prompt,
                prompt_version=f"{name}-{version}",
                system=system_prompt,
                # The configured CLI providers require a JSON object at the schema root.
                schema={
                    "type": "object",
                    "properties": {"score": {"type": "number", "minimum": 0, "maximum": 1}},
                    "required": ["score"],
                    "additionalProperties": False,
                },
            )
            judge_score = float(judged.data["score"])
            judge_status = "scored"
        except LlmUnavailable as error:
            # The judge is secondary; replay scores remain available when its call fails or caps.
            judge_score = None
            judge_status = "unavailable"
            judge_error = str(error)
    calls = len(router.records)
    if calls > call_cap:
        raise RuntimeError("router exceeded the evaluation call cap")
    if any(
        record.model != (judge_model if record.node == "eval_judge" and judge_model else model)
        for record in router.records
    ):
        raise ValueError("an eval call used a model other than the selected generator/judge model")
    judge_name, judge_version = prompt_identity("eval-judge", "v1")
    allowed_prompt_versions = {prompt_version, f"{judge_name}-{judge_version}"}
    for name in ("explain", "interpret", "shortlist-reasons", "retrospective"):
        try:
            prompt_identity(name)
        except ValueError:
            continue
        allowed_prompt_versions.add(f"{name}-v1")
    if any(record.prompt_version not in allowed_prompt_versions for record in router.records):
        raise ValueError("an eval call used a prompt version other than the selected version")
    score = score_replay(
        plan=observation.plan,
        actual_points=history.actual_points,
        availability=history.minutes_played,
        ungrounded_claims=observation.ungrounded_claims,
        schema_valid=observation.schema_valid,
        preference_adherence=observation.preference_adherence,
        bench=list(observation.bench),
        chip_baseline_points=observation.chip_baseline_points,
        owner_override_points=(
            observation.owner_override_points
            if observation.owner_override_points is not None
            else history.owner_override_points
        ),
        judge_explanation_score=judge_score,
    )
    if prompt_name is None:
        prompt_name = next(
            (
                name
                for name in ("explain", "interpret", "shortlist-reasons", "retrospective")
                if prompt_version.startswith(f"{name}-")
            ),
            "recommendation",
        )
    return EvaluationResult(
        history.gameweek,
        history.season_start_year,
        prompt_name,
        prompt_version,
        model,
        call_cap,
        calls,
        score,
        observation.preferences,
        judge_status,
        judge_error,
        [asdict(record) for record in router.records],
    )
