"""Replay finished Gameweeks without LLM calls and compare two variants on the same Gameweeks.

A variant names one way of producing the Plan: the current code (``baseline``) or a change to
projections or rules under test. Each variant replays the same Gameweeks from the same
pre-Deadline Snapshots, so their per-Gameweek differences are paired.
"""

from __future__ import annotations

import math
import statistics
import tempfile
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fpl_agent.history_replay import AVAILABILITY_MODES
from fpl_agent.plan import PlanRules
from fpl_agent.plan.optimiser import CANDIDATES_PER_POSITION
from fpl_agent.workflow import graph
from fpl_agent.workflow.graph import RecommendationWorkflow
from fpl_agent.workflow.preferences import HIT_EVIDENCE_SETTING, Preferences, to_plan_rules
from fpl_agent.workflow.store import AgentStore

from fpl_evals.deterministic import check_sources, score_plan
from fpl_evals.projection_accuracy import appearance_paid_twice
from fpl_evals.projection_spread import BEFORE, using
from fpl_evals.runner import HistoryReplay
from fpl_evals.workflow import (
    _MemorySnapshots,
    _snapshot_from_history,
    _team_from_history,
)

# The report splits the season where round 3 saw the agent turn: GW2-8 early, GW9 on later.
EARLY_LAST_GAMEWEEK = 8


@dataclass(frozen=True)
class ReplayVariant:
    """A named way to produce the Plan in the replay.

    ``availability`` selects how the replay Snapshot estimates who plays; ``prior`` adds the
    early-season prior from previous-season history. ``patch`` is entered
    around each Plan, so a variant can switch a projection or rule change on for the replay only.
    """

    name: str
    description: str
    availability: str = "estimated"
    prior: bool = False  # add the early-season prior (previous-season history) to the Snapshot
    minutes_from_starts: bool = False
    team_strength: bool = False
    strength_blend_weight: float = 0.5
    patch: Callable[[], AbstractContextManager[Any]] = field(default=nullcontext)
    # AgentStore settings for this variant's replay; a setting left out keeps the product default.
    settings: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.availability not in AVAILABILITY_MODES:
            raise ValueError(f"unknown availability mode: {self.availability}")


# Variants that predate #135 replay without the extra Hit margin, so their numbers stay comparable.
_NO_EVIDENCE_MARGIN = {HIT_EVIDENCE_SETTING: False}

VARIANTS: dict[str, ReplayVariant] = {
    variant.name: variant
    for variant in (
        ReplayVariant(
            "baseline",
            "Current projections and Hit policy; availability estimated from earlier Gameweeks.",
            settings=_NO_EVIDENCE_MARGIN,
        ),
        ReplayVariant(
            "blind",
            "Round-3 replay assumption: every player fully available.",
            availability="blind",
            settings=_NO_EVIDENCE_MARGIN,
        ),
        ReplayVariant(
            "prior",
            "Baseline plus the early-season prior: form, points per game, expected stats and "
            "minutes share blended toward last season's rates (#132).",
            prior=True,
            settings=_NO_EVIDENCE_MARGIN,
        ),
        ReplayVariant(
            "hits",
            "Baseline (no prior) plus the extra Hit margin for few matches played (#135).",
        ),
        ReplayVariant(
            "prior-hits",
            "The prior variant plus the extra Hit margin for few matches played (#135): a Hit "
            "must clear its cost and margin plus a margin that fades as Gameweeks are played.",
            prior=True,
        ),
        ReplayVariant(
            "minutes-from-starts",
            "Start and substitute appearance rates with recency-weighted minutes.",
            minutes_from_starts=True,
            settings=_NO_EVIDENCE_MARGIN,
        ),
        ReplayVariant(
            "team-strength",
            "Fixture difficulty blended with Snapshot club attack and defence strength (w=0.5).",
            team_strength=True,
            settings=_NO_EVIDENCE_MARGIN,
        ),
        ReplayVariant(
            "team-strength-full",
            "Snapshot club attack and defence strength without fixture difficulty (w=1.0).",
            team_strength=True,
            strength_blend_weight=1.0,
            settings=_NO_EVIDENCE_MARGIN,
        ),
        ReplayVariant(
            "minutes-and-team-strength",
            "Minutes from starts and fixture strength blended at w=0.5.",
            minutes_from_starts=True,
            team_strength=True,
            settings=_NO_EVIDENCE_MARGIN,
        ),
        ReplayVariant(
            "minutes-and-team-strength-full",
            "Minutes from starts and fixture strength with w=1.0.",
            minutes_from_starts=True,
            team_strength=True,
            strength_blend_weight=1.0,
            settings=_NO_EVIDENCE_MARGIN,
        ),
        ReplayVariant(
            "round-four-combined",
            "Early-season prior, minutes from starts, fixture strength blended at w=0.5, "
            "and the evidence-based Hit margin.",
            prior=True,
            minutes_from_starts=True,
            team_strength=True,
        ),
        ReplayVariant(
            "live",
            "The owner's live settings in December 2026: round-four-combined without the prior, "
            "which live Runs do not load.",
            minutes_from_starts=True,
            team_strength=True,
        ),
        ReplayVariant(
            "appearance-paid-twice",
            "live with the fault fixed in December 2026: minutes from starts counted appearance "
            "points twice.",
            minutes_from_starts=True,
            team_strength=True,
            patch=appearance_paid_twice,
        ),
        *(
            ReplayVariant(
                f"form-at-face-value{suffix}",
                f"{base} before form and points per game were pulled towards the average.",
                prior=bool(suffix),
                minutes_from_starts=True,
                team_strength=True,
                patch=lambda: using(BEFORE),
            )
            for suffix, base in (("", "live"), ("-prior", "round-four-combined"))
        ),
    )
}


def variant(name: str) -> ReplayVariant:
    try:
        return VARIANTS[name]
    except KeyError:
        known = ", ".join(sorted(VARIANTS))
        raise ValueError(f"unknown variant {name!r}; known variants: {known}") from None


def replay_season(
    load_history: Callable[[int], HistoryReplay],
    gameweeks: Iterable[int],
    preferences: Preferences,
    variants: Iterable[ReplayVariant],
) -> dict[str, dict[str, Any]]:
    """Replay each Gameweek once per variant; a Gameweek that cannot be loaded skips for all."""
    selected = list(variants)
    rows: dict[str, list[dict[str, Any]]] = {v.name: [] for v in selected}
    skipped: dict[str, list[dict[str, Any]]] = {v.name: [] for v in selected}
    for gameweek in gameweeks:
        try:
            history = load_history(gameweek)
        except Exception as error:  # noqa: BLE001 - recorded as the Gameweek's skip reason
            for v in selected:
                skipped[v.name].append(_skip(gameweek, error))
            continue
        for v in selected:
            try:
                rows[v.name].append(replay_gameweek(history, preferences, v))
            except Exception as error:  # noqa: BLE001 - recorded as the Gameweek's skip reason
                skipped[v.name].append(_skip(gameweek, error))
    return {v.name: summarise(v, rows[v.name], skipped[v.name]) for v in selected}


def replay_gameweek(
    history: HistoryReplay, preferences: Preferences, variant: ReplayVariant
) -> dict[str, Any]:
    """Plan one Gameweek with the deterministic workflow and score it on the realised points."""
    gameweek = history.gameweek
    prior_picks = history.raw.get("picks_before_gameweek") or {}
    if not prior_picks.get("picks"):
        raise ValueError("the preceding squad is unavailable")
    with variant.patch(), _whole_candidate_pool():
        plan = _deterministic_plan(history, preferences, variant)
    actual_plan = _picks_plan(
        history.raw.get("picks_for_gameweek") or {},
        history.raw.get("transfers_for_gameweek", []),
        history,
        include_hit_cost=True,
    )
    keep_plan = _picks_plan(prior_picks, [], history, include_hit_cost=False)
    score = score_plan(
        plan=plan,
        actual_points=history.actual_points,
        availability=history.minutes_played,
        owner_plan=actual_plan,
        template_plan={},
        transfer_plan=keep_plan,
    )
    facts = _player_facts(history)
    claims = [
        {"field": f"player:{pid}", "value": facts[f"player:{pid}"], "gameweek": gameweek}
        for pid in _plan_player_ids(plan)
    ]
    owner_actual = history.owner_override_points
    return {
        "gameweek": gameweek,
        "mode": "deterministic fallback; no LLM calls",
        "agent_points": score["agent_points"],
        "owner_plan_points": score["owner_points"],
        "owner_actual_points": owner_actual,
        "alpha_vs_owner_actual": (
            score["agent_points"] - owner_actual if owner_actual is not None else None
        ),
        "alpha_vs_owner_plan": score["agent_points"] - score["owner_points"],
        "keep_team_points": score["keep_team_points"],
        "alpha_vs_keep_team": score["agent_points"] - score["keep_team_points"],
        "template_points": None,
        "alpha_vs_template": None,
        "template_status": "unavailable: no historical template plan source in the eval suite",
        "effects": score["effects"],
        "hits": int(plan.get("hits", 0)),
        "captain": plan.get("captain"),
        "transfers": [[t["out_id"], t["in_id"]] for t in plan.get("transfers", [])],
        "projected_net_gain": plan.get("net_gain"),
        "source_claim_count": len(claims),
        "source_errors": check_sources(claims, {"gameweek": gameweek, "facts": facts}),
        "plan_schema_valid": bool(plan.get("starting_xi") and plan.get("captain")),
        "llm_calls": 0,
    }


def summarise(
    variant: ReplayVariant, rows: list[dict[str, Any]], skipped: list[dict[str, Any]]
) -> dict[str, Any]:
    """One variant's season result; every count is computed from the Gameweek rows."""
    hit_effects = [int(row["effects"].get("hits", 0)) for row in rows]
    return {
        "variant": variant.name,
        "description": variant.description,
        "replay": {
            "availability": variant.availability,
            "prior": variant.prior,
            "minutes_from_starts": variant.minutes_from_starts,
            "team_strength": variant.team_strength,
            "strength_blend_weight": variant.strength_blend_weight,
            "settings": variant.settings,
            "candidate_pool": (
                "every player with an earlier match; the optimiser keeps its top "
                f"{CANDIDATES_PER_POSITION} per position, as in a live Run"
            ),
        },
        "llm_calls": 0,
        "agent_points_total": sum(int(row["agent_points"]) for row in rows),
        "agent_points_vs_owner_actual": _aggregate(rows, "alpha_vs_owner_actual"),
        "agent_points_vs_owner_plan": _aggregate(rows, "alpha_vs_owner_plan"),
        "agent_points_vs_keep_team": _aggregate(rows, "alpha_vs_keep_team"),
        "hit_weeks": sum(1 for points in hit_effects if points < 0),
        "hit_points": sum(hit_effects),
        "source_error_count": sum(len(row["source_errors"]) for row in rows),
        "gameweeks": rows,
        "skipped": skipped,
    }


def compare(base: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    """Paired difference ``other - base`` in agent points over the Gameweeks both replayed."""
    base_points = {int(r["gameweek"]): int(r["agent_points"]) for r in base["gameweeks"]}
    other_points = {int(r["gameweek"]): int(r["agent_points"]) for r in other["gameweeks"]}
    paired = sorted(set(base_points) & set(other_points))
    rows = [
        {
            "gameweek": gw,
            "base_points": base_points[gw],
            "variant_points": other_points[gw],
            "difference": other_points[gw] - base_points[gw],
        }
        for gw in paired
    ]
    return {
        "base": base["variant"],
        "variant": other["variant"],
        "gameweeks": rows,
        "overall": _paired_stats(rows),
        "early": _paired_stats([r for r in rows if r["gameweek"] <= EARLY_LAST_GAMEWEEK]),
        "later": _paired_stats([r for r in rows if r["gameweek"] > EARLY_LAST_GAMEWEEK]),
        "unpaired_gameweeks": sorted(set(base_points) ^ set(other_points)),
    }


def format_comparison(result: dict[str, Any]) -> str:
    lines = [
        f"Paired replay: {result['variant']} minus {result['base']} (agent points)",
        "",
        f"{'GW':>3} {result['base']:>12} {result['variant']:>12} {'difference':>11}",
    ]
    lines += [
        f"{r['gameweek']:>3} {r['base_points']:>12} {r['variant_points']:>12} "
        f"{r['difference']:>+11}"
        for r in result["gameweeks"]
    ]
    lines.append("")
    for label, key in (
        ("All", "overall"),
        (f"Early (GW2-{EARLY_LAST_GAMEWEEK})", "early"),
        (f"Later (GW{EARLY_LAST_GAMEWEEK + 1} on)", "later"),
    ):
        stats = result[key]
        lines.append(
            f"{label}: N={stats['gameweeks']}, mean difference "
            f"{_number(stats['mean_difference'])}, standard error "
            f"{_number(stats['standard_error'], signed=False)}"
        )
    if result["unpaired_gameweeks"]:
        lines.append(f"Unpaired Gameweeks left out: {result['unpaired_gameweeks']}")
    return "\n".join(lines)


def _paired_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    differences = [float(r["difference"]) for r in rows]
    if not differences:
        return {"gameweeks": 0, "mean_difference": None, "standard_error": None}
    standard_error = (
        statistics.stdev(differences) / math.sqrt(len(differences))
        if len(differences) > 1
        else None
    )
    return {
        "gameweeks": len(differences),
        "mean_difference": statistics.fmean(differences),
        "standard_error": standard_error,
    }


def _number(value: float | None, *, signed: bool = True) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.2f}" if signed else f"{value:.2f}"


def _skip(gameweek: int, error: Exception) -> dict[str, Any]:
    return {"gameweek": gameweek, "reason": f"{type(error).__name__}: {error}"}


def _whole_candidate_pool() -> AbstractContextManager[Any]:
    """Let the Plan buy any candidate: a live Run buys accepted cards only, but nobody swipes here."""

    def rules(merged: dict[str, Any]) -> PlanRules:
        return replace(to_plan_rules(merged), buy_only_accepted=False)

    return patch.object(graph, "to_plan_rules", rules)


def _deterministic_plan(
    history: HistoryReplay, preferences: Preferences, variant: ReplayVariant
) -> dict[str, Any]:
    snapshot = _snapshot_from_history(
        history, availability=variant.availability, prior=variant.prior
    )
    team = _team_from_history(history)
    with tempfile.TemporaryDirectory(prefix="fpl-eval-deterministic-") as temporary:
        store = AgentStore(Path(temporary) / "agent.db")
        store.save_preferences(preferences)
        for key, value in variant.settings.items():
            store.set_setting(key, value)
        store.set_setting("projection_minutes_from_starts", variant.minutes_from_starts)
        store.set_setting("projection_team_strength", variant.team_strength)
        store.set_setting("projection_strength_blend_weight", variant.strength_blend_weight)

        def forbidden_router() -> Any:
            raise AssertionError("the deterministic workflow attempted to construct an LLM router")

        workflow = RecommendationWorkflow(
            store=store,
            snapshots=_MemorySnapshots(),  # type: ignore[arg-type]
            fetch_snapshot=lambda: snapshot,
            fetch_team=lambda _snapshot: team,
            router_factory=forbidden_router,
            fetch_attempts=1,
            time_budget_s=0.0,
            llm_reserve_s=0.0,
        )
        try:
            result = workflow.run()
        finally:
            workflow.close()
        if result.status != "done" or result.plan is None:
            raise RuntimeError((result.failure or {}).get("message", "no Plan was produced"))
        return result.plan


def _picks_plan(
    body: dict[str, Any],
    transfers: list[dict[str, Any]],
    history: HistoryReplay,
    *,
    include_hit_cost: bool,
) -> dict[str, Any]:
    picks = body.get("picks", [])
    starters = [int(pick["element"]) for pick in picks if int(pick.get("position", 16)) <= 11]
    bench = [int(pick["element"]) for pick in picks if int(pick.get("position", 0)) > 11]
    captain = next((int(pick["element"]) for pick in picks if pick.get("is_captain")), None)
    history_row = next(
        (
            row
            for row in history.raw.get("entry_history_current", [])
            if int(row.get("event", 0)) == history.gameweek
        ),
        {},
    )
    return {
        "starting_xi": starters,
        "bench": bench,
        "captain": captain,
        "chip": body.get("active_chip"),
        "hit_cost": int(history_row.get("event_transfers_cost", 0)) if include_hit_cost else 0,
        "transfers": [
            {"in_id": int(t["element_in"]), "out_id": int(t["element_out"])} for t in transfers
        ],
    }


def _player_facts(history: HistoryReplay) -> dict[str, Any]:
    elements = _snapshot_from_history(history).bootstrap["elements"]
    return {
        f"player:{int(p['id'])}": {
            "id": int(p["id"]),
            "name": p.get("web_name"),
            "position": p.get("element_type"),
            "team": p.get("team"),
        }
        for p in elements
    }


def _plan_player_ids(plan: dict[str, Any]) -> set[int]:
    ids = {int(pid) for pid in plan.get("starting_xi", [])}
    ids.update(int(pid) for pid in plan.get("bench", []))
    ids.add(int(plan.get("captain", 0)))
    return ids - {0}


def _aggregate(rows: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    values = [float(row[key]) for row in rows if row.get(key) is not None]
    if not values:
        return None
    return {
        "gameweeks": len(values),
        "mean": statistics.fmean(values),
        "spread": statistics.pstdev(values),
        "standard_error": (
            statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None
        ),
    }


def replay_from_fpl(
    client: Any,
    *,
    data_dir: Path,
    team_id: int,
    variants: Iterable[ReplayVariant],
    gameweeks: Iterable[int] | None = None,
    preferences: Preferences | None = None,
) -> dict[str, dict[str, Any]]:
    """Replay finished Gameweeks of the current season from FPL's public history endpoints.

    Responses are cached under ``data_dir/eval-cache``; the owner's Preferences come from
    ``data_dir/agent.db`` unless given. Use a copy of the owner's data folder.
    """
    from fpl_evals.history import HistoryReplaySource

    if preferences is None:
        preferences = AgentStore(data_dir / "agent.db").load_preferences()
    source = HistoryReplaySource(client, cache_dir=data_dir / "eval-cache")
    preference_ids = sorted({bet.player_id for bet in preferences.conviction_bets})
    if gameweeks is None:
        bootstrap = client.get("/bootstrap-static/").body
        gameweeks = [int(e["id"]) for e in bootstrap["events"] if e.get("finished")]
    return replay_season(
        lambda gw: source.load(gw, team_id=team_id, extra_candidate_ids=preference_ids),
        gameweeks,
        preferences,
        variants,
    )
