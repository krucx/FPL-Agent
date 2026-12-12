"""Replay and score one Gameweek using a history-only input bundle and the agent Router."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from inspect import signature
from typing import Any, Protocol

from fpl_agent.llm.prompts import load_prompt, prompt_identity
from fpl_agent.llm.router import LlmUnavailable, Router
from fpl_agent.retro import RETRO_SCHEMA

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
    prompt_outputs: dict[str, str] = field(default_factory=dict)
    projections: dict[str, Any] = field(default_factory=dict)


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
    judge_model: str | None = None
    judge_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    prompt_outputs: dict[str, str] = field(default_factory=dict)
    plan: dict[str, Any] = field(default_factory=dict)
    projections: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.score.schema_valid and self.score.ungrounded_claims == 0

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("prompt_outputs")
        return {
            **data,
            "generator_model": self.model,
            "passed": self.passed,
            "score": self.score.to_dict(),
        }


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
    judge_node = router.config.nodes.get("eval_judge")
    effective_judge_model = (
        judge_model or next((choice.model for choice in judge_node.providers if choice.model), None)
        if judge_node
        else judge_model
    ) or model
    judge_score = observation.judge_explanation_score
    judge_results: dict[str, dict[str, Any]] = {}
    judge_status = "scored" if judge_score is not None else "not_requested"
    judge_error = None
    outputs: dict[str, str] = {}
    if judge and judge_score is None:
        if not observation.explanation:
            judge_status = "skipped_no_explanation"
        elif "eval_judge" not in router.config.nodes:
            judge_status = "skipped_no_router_node"
        else:
            judge_status = "unavailable"
    if judge:
        outputs = dict(observation.prompt_outputs)
        if observation.explanation:
            outputs.setdefault("explain", observation.explanation)
        outputs = {
            name: value for name, value in outputs.items() if name in JUDGE_PROMPTS and value
        }
    if judge and judge_node:
        if "retrospective" not in outputs and "retrospective" in router.config.nodes:
            try:
                outputs["retrospective"] = _generate_historical_retrospective(
                    history,
                    observation,
                    router,
                    prompt_version if prompt_version.startswith("retrospective-") else None,
                )
            except (LlmUnavailable, ValueError) as error:
                judge_error = f"retrospective generation failed: {error}"
        try:
            for selected_prompt_name, output in outputs.items():
                rubric_name = JUDGE_PROMPTS[selected_prompt_name]
                name, version = prompt_identity(rubric_name)
                rubric = load_prompt(name, version)
                user_prompt, system_prompt = rubric.render(
                    {
                        "output": output,
                        "snapshot": observation.snapshot_context,
                        "owner_strategy": json.dumps(observation.preferences, sort_keys=True),
                    }
                )
                judged = router.call(
                    "eval_judge",
                    user_prompt,
                    prompt_version=f"{name}-{version}",
                    prompt_name=name,
                    system=system_prompt,
                    schema=JUDGE_SCHEMA,
                )
                judge_results[selected_prompt_name] = validate_judge_result(judged.data)
            judge_score = judge_results.get("explain", {}).get("mean", judge_score)
            judge_status = "scored" if judge_results else "skipped_no_outputs"
        except (LlmUnavailable, ValueError) as error:
            # The judge is secondary; replay scores remain available when its call fails or caps.
            judge_score = judge_results.get("explain", {}).get(
                "mean", observation.judge_explanation_score
            )
            judge_status = "unavailable"
            judge_error = str(error)
    calls = len(router.records)
    if calls > call_cap:
        raise RuntimeError("router exceeded the evaluation call cap")
    if any(
        record.model != (effective_judge_model if record.node == "eval_judge" else model)
        for record in router.records
    ):
        raise ValueError("an eval call used a model other than the selected generator/judge model")
    allowed_prompt_versions = {prompt_version}
    for rubric_name in JUDGE_PROMPTS.values():
        judge_name, judge_version = prompt_identity(rubric_name)
        allowed_prompt_versions.add(f"{judge_name}-{judge_version}")
    for name in JUDGE_PROMPTS:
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
            (name for name in JUDGE_PROMPTS if prompt_version.startswith(f"{name}-")),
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
        effective_judge_model if judge and judge_node else None,
        judge_results,
        outputs,
        observation.plan,
        observation.projections,
    )


JUDGE_PROMPTS = {
    "explain": "eval-judge-explain",
    "interpret": "eval-judge-interpret",
    "shortlist-curation": "eval-judge-shortlist-curation",
    "retrospective": "eval-judge-retrospective",
}
_DIMENSIONS = ("faithfulness", "clarity", "tone", "strategy")
JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "dimensions": {
            "type": "object",
            "properties": {
                dimension: {
                    "type": "object",
                    "properties": {
                        "score": {"type": "number", "minimum": 0, "maximum": 1},
                        "reason": {
                            "type": "string",
                            "minLength": 1,
                            "maxLength": 240,
                            "pattern": "^[^\\r\\n]+$",
                        },
                    },
                    "required": ["score", "reason"],
                    "additionalProperties": False,
                }
                for dimension in _DIMENSIONS
            },
            "required": list(_DIMENSIONS),
            "additionalProperties": False,
        },
        "mean": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": ["dimensions", "mean"],
    "additionalProperties": False,
}


def validate_judge_result(value: Any) -> dict[str, Any]:
    """Validate dimensions and normalize the mean from their four scores."""
    import jsonschema

    jsonschema.validate(value, JUDGE_SCHEMA)
    scores = [float(value["dimensions"][dimension]["score"]) for dimension in _DIMENSIONS]
    expected = sum(scores) / len(scores)
    if abs(float(value["mean"]) - expected) > 0.02:
        raise ValueError("judge mean does not match the four dimension scores")
    if any("\n" in value["dimensions"][dimension]["reason"] for dimension in _DIMENSIONS):
        raise ValueError("judge reasons must each be one line")
    normalized = dict(value)
    normalized["mean"] = expected
    return normalized


def _generate_historical_retrospective(
    history: HistoryReplay, observation: ReplayObservation, router: Router, version: str | None
) -> str:
    """Generate a grounded retrospective output when no saved narrative exists for a GW."""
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
    )
    comparison = {
        "gameweek": history.gameweek,
        "agent_realised_points": score.realised_points,
        "owner_actual_points": history.owner_override_points,
        "agent_minus_owner": score.agent_points_against_override,
        "captain_hit": score.captain_hit_rate,
        "hit_efficiency": score.hit_efficiency,
        "hit_cost": int(observation.plan.get("hit_cost", 0)),
        "chip": observation.plan.get("chip"),
    }
    prompt = load_prompt("retrospective", version)
    user_prompt, system_prompt = prompt.render(
        {"comparison_json": json.dumps(comparison, sort_keys=True)}
    )
    result = router.call(
        "retrospective",
        user_prompt,
        prompt_version=f"{prompt.name}-{prompt.version}",
        prompt_name=prompt.name,
        system=system_prompt,
        schema=RETRO_SCHEMA,
    )
    return json.dumps(result.data, sort_keys=True)
