"""Deterministic scores for replays built from FPL's own current-season history."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ReplayScore:
    realised_points: int
    captain_hit_rate: bool
    chip_value: int | None
    hit_efficiency: int
    ungrounded_claims: int
    schema_valid: bool
    preference_adherence: float
    judge_explanation_score: float | None
    agent_points_against_override: int | None
    replay_label: str = "approximate availability"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def score_replay(
    *,
    plan: dict[str, Any],
    actual_points: dict[int, int],
    availability: dict[int, int],
    ungrounded_claims: int,
    schema_valid: bool,
    preference_adherence: float,
    bench: list[int] | None = None,
    chip_baseline_points: int | None = None,
    owner_override_points: int | None = None,
    judge_explanation_score: float | None = None,
) -> ReplayScore:
    """Score observed points; FPL minutes approximate whether a player was available."""
    if ungrounded_claims < 0 or not 0 <= preference_adherence <= 1:
        raise ValueError("claim count must be non-negative and preference adherence in [0, 1]")
    lineup = [int(pid) for pid in plan.get("starting_xi", [])]
    captain = int(plan.get("captain", 0) or 0)
    points = {int(pid): int(value) for pid, value in actual_points.items()}
    minutes = {int(pid): int(value) for pid, value in availability.items()}
    played = lambda player_id: minutes.get(player_id, 0) > 0
    base = sum(points.get(pid, 0) for pid in lineup if played(pid))
    captain_points = points.get(captain, 0) if played(captain) else 0
    chip = plan.get("chip")
    chip_value: int | None = None
    if chip in {"bench_boost", "bboost"}:
        chip_value = sum(points.get(int(pid), 0) for pid in bench or [] if played(int(pid)))
    elif chip in {"triple_captain", "3xc"}:
        chip_value = captain_points * 2
    elif chip in {"free_hit", "freehit", "wildcard"} and chip_baseline_points is not None:
        chip_value = base + captain_points - chip_baseline_points
    realised = base + captain_points + (chip_value or 0) - int(plan.get("hit_cost", 0))
    transfers = plan.get("transfers", [])
    net_transfer_points = sum(
        points.get(int(item.get("in_id", item.get("in", 0))), 0)
        - points.get(int(item.get("out_id", item.get("out", 0))), 0)
        for item in transfers
    )
    hit_efficiency = net_transfer_points - int(plan.get("hit_cost", 0))
    against_override = None if owner_override_points is None else realised - owner_override_points
    return ReplayScore(
        realised_points=realised,
        captain_hit_rate=captain_points > 0,
        chip_value=chip_value,
        hit_efficiency=hit_efficiency,
        ungrounded_claims=ungrounded_claims,
        schema_valid=schema_valid,
        preference_adherence=preference_adherence,
        judge_explanation_score=judge_explanation_score,
        agent_points_against_override=against_override,
    )
