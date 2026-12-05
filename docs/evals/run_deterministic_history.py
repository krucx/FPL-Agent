"""Run the history replay and deterministic scorers without any LLM calls.

Run from the repository root with:

    cd evals && uv run python ../docs/evals/run_deterministic_history.py \
      --team-id 6309720 --data-dir /path/to/copied/data --output /path/to/result.json

The no-LLM workflow uses the production graph's deterministic fallback. Gameweek 1 is skipped
because the current-season API has no preceding squad from which to reconstruct its inputs.
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplClient
from fpl_agent.workflow.graph import RecommendationWorkflow
from fpl_agent.workflow.preferences import Preferences
from fpl_agent.workflow.store import AgentStore

from fpl_evals.deterministic import check_sources, score_plan
from fpl_evals.history import HistoryReplaySource
from fpl_evals.workflow import _MemorySnapshots, _snapshot_from_history, _team_from_history


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--team-id", type=int, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    preferences = AgentStore(args.data_dir / "agent.db").load_preferences()
    client = FplClient()
    history_source = HistoryReplaySource(
        client,
        cache_dir=args.data_dir / "eval-cache",
        candidate_limit_per_position=4,
    )
    bootstrap = client.get("/bootstrap-static/").body
    gameweeks = [int(event["id"]) for event in bootstrap["events"] if event.get("finished")]
    rows: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    for gameweek in gameweeks:
        try:
            history = history_source.load(gameweek, team_id=args.team_id)
            _add_preference_players(history, preferences, client)
            target_picks = client.get(f"/entry/{args.team_id}/event/{gameweek}/picks/").body
            prior_picks = history.raw.get("picks_before_gameweek") or {}
            if not prior_picks.get("picks"):
                raise ValueError("the preceding squad is unavailable")
            plan = _deterministic_plan(history, preferences)
            actual_plan = _picks_plan(
                target_picks,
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
                {
                    "field": f"player:{player_id}",
                    "value": facts[f"player:{player_id}"],
                    "gameweek": gameweek,
                }
                for player_id in _plan_player_ids(plan)
            ]
            source_errors = check_sources(
                claims,
                {"gameweek": gameweek, "facts": facts},
            )
            owner_actual_points = history.owner_override_points
            rows.append(
                {
                    "gameweek": gameweek,
                    "mode": "deterministic fallback; no LLM calls",
                    "agent_points": score["agent_points"],
                    "owner_plan_points": score["owner_points"],
                    "owner_actual_points": owner_actual_points,
                    "alpha_vs_owner_actual": (
                        score["agent_points"] - owner_actual_points
                        if owner_actual_points is not None
                        else None
                    ),
                    "alpha_vs_owner_plan": score["agent_points"] - score["owner_points"],
                    "keep_team_points": score["keep_team_points"],
                    "alpha_vs_keep_team": score["agent_points"] - score["keep_team_points"],
                    "template_points": None,
                    "alpha_vs_template": None,
                    "template_status": "unavailable: no historical template plan source in the eval suite",
                    "effects": score["effects"],
                    "source_claim_count": len(claims),
                    "source_errors": source_errors,
                    "plan_schema_valid": bool(plan.get("starting_xi") and plan.get("captain")),
                    "llm_calls": 0,
                    "cost": "subscription CLI, no per-call price",
                }
            )
        except Exception as error:
            skipped.append({"gameweek": gameweek, "reason": f"{type(error).__name__}: {error}"})

    result = {
        "season_start_year": min(
            datetime.fromisoformat(event["deadline_time"]).year for event in bootstrap["events"]
        ),
        "finished_gameweeks": gameweeks,
        "llm_calls": 0,
        "cost": "subscription CLI, no per-call price",
        "baseline_note": "No historical template plan source is available; template alpha is omitted.",
        "agent_points_vs_owner_actual": _aggregate(rows, "alpha_vs_owner_actual"),
        "agent_points_vs_owner_plan": _aggregate(rows, "alpha_vs_owner_plan"),
        "agent_points_vs_keep_team": _aggregate(rows, "alpha_vs_keep_team"),
        "source_error_count": sum(len(row["source_errors"]) for row in rows),
        "gameweeks": rows,
        "skipped": skipped,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps({k: v for k, v in result.items() if k not in {"gameweeks", "skipped"}}, indent=2)
    )
    print(f"Saved {len(rows)} Gameweeks and {len(skipped)} skips to {args.output}")
    client._http.close()
    return 0


def _deterministic_plan(history, preferences: Preferences) -> dict[str, Any]:
    snapshot = _snapshot_from_history(history)
    team = _team_from_history(history)
    with tempfile.TemporaryDirectory(prefix="fpl-eval-deterministic-") as temporary:
        store = AgentStore(Path(temporary) / "agent.db")
        store.save_preferences(preferences)

        def forbidden_router():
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


def _add_preference_players(history, preferences: Preferences, client: FplClient) -> None:
    """Make explicitly locked or banned players available to the historical Snapshot."""
    player_ids = {bet.player_id for bet in preferences.conviction_bets}
    history.raw["candidate_ids"] = sorted(set(history.raw.get("candidate_ids", [])) | player_ids)
    for player_id in player_ids - set(history.raw.get("player_history", {})):
        body = client.get(f"/element-summary/{player_id}/").body
        history.raw.setdefault("player_history", {})[player_id] = [
            row for row in body.get("history", []) if int(row["round"]) < history.gameweek
        ]


def _picks_plan(
    body: dict[str, Any], transfers: list[dict[str, Any]], history, *, include_hit_cost: bool
) -> dict[str, Any]:
    picks = body.get("picks", [])
    starters = [int(pick["element"]) for pick in picks if int(pick.get("position", 16)) <= 11]
    bench = [int(pick["element"]) for pick in picks if int(pick.get("position", 0)) > 11]
    captain = next((int(pick["element"]) for pick in picks if pick.get("is_captain")), None)
    transfer_rows = [
        {"in_id": int(t["element_in"]), "out_id": int(t["element_out"])} for t in transfers
    ]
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
        "transfers": transfer_rows,
    }


def _player_facts(history) -> dict[str, Any]:
    elements = _snapshot_from_history(history).bootstrap["elements"]
    facts = {}
    for player in elements:
        player_id = int(player["id"])
        facts[f"player:{player_id}"] = {
            "id": player_id,
            "name": player.get("web_name"),
            "position": player.get("element_type"),
            "team": player.get("team"),
        }
    return facts


def _plan_player_ids(plan: dict[str, Any]) -> set[int]:
    ids = {int(player_id) for player_id in plan.get("starting_xi", [])}
    ids.update(int(player_id) for player_id in plan.get("bench", []))
    ids.add(int(plan.get("captain", 0)))
    return ids - {0}


def _aggregate(rows: list[dict[str, Any]], key: str) -> dict[str, int | float] | None:
    values = [float(row[key]) for row in rows if row.get(key) is not None]
    if not values:
        return None
    return {
        "gameweeks": len(values),
        "mean": statistics.fmean(values),
        "spread": statistics.pstdev(values),
    }


if __name__ == "__main__":
    raise SystemExit(main())
