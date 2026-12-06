"""Adapter that feeds history-only data through the real Recommendation workflow."""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplResponse
from fpl_agent.llm.router import Router
from fpl_agent.plan import OwnedPlayer, Team
from fpl_agent.snapshot import Snapshot
from fpl_agent.workflow.graph import RecommendationWorkflow
from fpl_agent.workflow.preferences import Preferences
from fpl_agent.workflow.store import AgentStore
from opentelemetry.trace import Tracer

from fpl_evals.runner import HistoryReplay, ReplayObservation


class _MemorySnapshots:
    """Satisfy the workflow storage seam without writing an evaluation Snapshot to disk."""

    def save(self, snapshot: Snapshot) -> Path:
        return Path(f"memory://gw{snapshot.gameweek}")


class WorkflowReplayEngine:
    """Run the production graph against an FPL-history reconstruction in dry-run mode."""

    def __init__(self, *, preferences: Preferences, tracer: Tracer | None = None) -> None:
        self.preferences = preferences
        self.tracer = tracer

    def __call__(
        self, history: HistoryReplay, router: Router, *, prompt_version: str, dry_run: bool
    ) -> ReplayObservation:
        if not dry_run:
            raise ValueError("FPL history replay must run in dry-run mode")
        snapshot = _snapshot_from_history(history)
        team = _team_from_history(history)
        with tempfile.TemporaryDirectory(prefix="fpl-eval-") as temporary:
            store = AgentStore(Path(temporary) / "agent.db")
            store.save_preferences(self.preferences)
            workflow = RecommendationWorkflow(
                store=store,
                snapshots=_MemorySnapshots(),  # type: ignore[arg-type]
                fetch_snapshot=lambda: snapshot,
                fetch_team=lambda _snapshot: team,
                router_factory=lambda: router,
                fetch_attempts=1,
                prompt_version=prompt_version,
                tracer=self.tracer,
            )
            try:
                result = workflow.run()
            finally:
                workflow.close()
        if result.status != "done" or result.plan is None:
            failure = (result.failure or {}).get("message", "workflow did not produce a plan")
            raise RuntimeError(f"historical Recommendation workflow failed: {failure}")
        return ReplayObservation(
            plan=result.plan,
            schema_valid=True,
            ungrounded_claims=int((result.metrics or {}).get("grounding_rejections", 0)),
            preference_adherence=_preference_adherence(
                result.plan, self.preferences, history.gameweek
            ),
            explanation=(result.explanation or {}).get("summary", ""),
            bench=tuple(result.plan.get("bench", [])),
            owner_override_points=history.owner_override_points,
            preferences=self.preferences.model_dump(mode="json"),
            snapshot_context=json.dumps(
                {
                    "gameweek": snapshot.gameweek,
                    "bootstrap": snapshot.bootstrap,
                    "fixtures": snapshot.fixtures,
                },
                sort_keys=True,
            ),
            prompt_outputs={
                "explain": (result.explanation or {}).get("summary", ""),
                "interpret": json.dumps(result.rules or {}, sort_keys=True),
                "shortlist-reasons": json.dumps(
                    [
                        {"player_id": card.get("player_id"), "reason": card.get("reason", "")}
                        for card in result.shortlist
                    ],
                    sort_keys=True,
                ),
                **(
                    {"retrospective": str(history.raw["retrospective_output"])}
                    if history.raw.get("retrospective_output")
                    else {}
                ),
            },
        )


def _snapshot_from_history(history: HistoryReplay) -> Snapshot:
    raw = history.raw
    bootstrap = dict(raw["bootstrap"])
    gameweek = history.gameweek
    bootstrap["events"] = [
        {**event, "is_next": int(event["id"]) == gameweek} for event in bootstrap["events"]
    ]
    selected = set(raw.get("candidate_ids", []))
    picks = raw.get("picks_before_gameweek") or {}
    selected.update(int(p["element"]) for p in picks.get("picks", []))
    fixtures_by_id = {
        int(fixture["id"]): fixture for fixture in raw["fixtures"] if fixture.get("id") is not None
    }
    previous: dict[int, dict[str, Any]] = {}
    for player_id, rows in raw.get("player_history", {}).items():
        valid = sorted(
            (r for r in rows if int(r["round"]) < gameweek), key=lambda r: int(r["round"])
        )
        if valid:
            previous[int(player_id)] = valid[-1]
    elements = []
    for original in bootstrap["elements"]:
        player_id = int(original["id"])
        if player_id not in selected:
            continue
        player = dict(original)
        rows = sorted(
            raw.get("player_history", {}).get(player_id, []), key=lambda r: int(r["round"])
        )
        last = previous.get(player_id)
        if last:
            fixture = fixtures_by_id.get(int(last.get("fixture", 0)))
            if fixture is not None:
                player["team"] = int(
                    fixture["team_h"] if last.get("was_home") else fixture["team_a"]
                )
            if last.get("value") is not None:
                player["now_cost"] = int(last["value"])
            player["minutes"] = sum(int(r.get("minutes", 0)) for r in rows)
            player["total_points"] = sum(int(r.get("total_points", 0)) for r in rows)
            player["clean_sheets"] = sum(int(r.get("clean_sheets", 0)) for r in rows)
            player["form"] = str(
                round(
                    sum(int(r.get("total_points", 0)) for r in rows[-3:]) / max(1, len(rows[-3:])),
                    2,
                )
            )
            player["points_per_game"] = str(round(player["total_points"] / max(1, len(rows)), 2))
            played = max(1, player["minutes"] / 90)
            player["expected_goals_per_90"] = str(
                sum(float(r.get("expected_goals", 0) or 0) for r in rows) / played
            )
            player["expected_assists_per_90"] = str(
                sum(float(r.get("expected_assists", 0) or 0) for r in rows) / played
            )
        # Do not feed target-GW availability or points into the pre-deadline Plan. Historical
        # minutes remain available separately to the deterministic scorer as approximate
        # availability after the Plan has been produced.
        player["status"] = "a"
        player["chance_of_playing_next_round"] = 100
        elements.append(player)
    bootstrap["elements"] = elements
    now = datetime.now(UTC)
    responses = {
        "/bootstrap-static/": FplResponse("/bootstrap-static/", now, bootstrap),
        "/fixtures/": FplResponse("/fixtures/", now, raw["fixtures"]),
    }
    return Snapshot(gameweek, now, responses)


def _team_from_history(history: HistoryReplay) -> Team:
    raw = history.raw
    picks = (raw.get("picks_before_gameweek") or {}).get("picks", [])
    if len(picks) != 15:
        raise ValueError("FPL history must contain the 15-player squad before the replayed GW")
    prior_row = next(
        (
            r
            for r in raw.get("entry_history_current", [])
            if int(r.get("event", 0)) == history.gameweek - 1
        ),
        None,
    )
    if prior_row is None:
        raise ValueError("FPL history is missing bank/value for the squad before the replayed GW")
    cap = int(raw["bootstrap"].get("game_settings", {}).get("transfers_cap", 5))
    free_transfers = 1
    all_transfers = raw.get("transfers_before_gameweek", [])
    for gw in range(1, history.gameweek):
        count = sum(1 for transfer in all_transfers if int(transfer.get("event", 0)) == gw)
        free_transfers = max(1, min(cap, free_transfers - count + 1))
    elements = {int(player["id"]): player for player in raw["bootstrap"]["elements"]}
    player_history = raw.get("player_history", {})
    selling_prices = {
        int(pick["element"]): _historical_selling_price(
            int(pick["element"]),
            history.gameweek,
            elements,
            player_history,
            all_transfers,
        )
        for pick in picks
    }
    return Team(
        tuple(OwnedPlayer(int(p["element"]), selling_prices[int(p["element"])]) for p in picks),
        int(prior_row.get("bank", 0)),
        free_transfers,
    )


def _historical_selling_price(
    player_id: int,
    gameweek: int,
    elements: dict[int, dict[str, Any]],
    player_history: dict[int, list[dict[str, Any]]],
    transfers: list[dict[str, Any]],
) -> int:
    """Reconstruct the historical FPL sell price; public picks omit ``selling_price``."""
    element = elements.get(player_id, {})
    start_price = int(element.get("now_cost", 0)) - int(element.get("cost_change_start", 0))
    price_rows = [
        row
        for row in player_history.get(player_id, [])
        if int(row.get("round", gameweek)) < gameweek and row.get("value") is not None
    ]
    current_price = int(price_rows[-1]["value"]) if price_rows else start_price
    purchases = [
        row
        for row in transfers
        if int(row.get("event", gameweek)) < gameweek
        and int(row.get("element_in", 0)) == player_id
        and row.get("element_in_cost") is not None
    ]
    purchase_price = int(purchases[-1]["element_in_cost"]) if purchases else start_price
    if current_price <= purchase_price:
        return current_price
    return purchase_price + (current_price - purchase_price) // 2


def _preference_adherence(plan: dict[str, Any], prefs: Preferences, gameweek: int) -> float:
    xi = {int(p) for p in plan.get("starting_xi", [])}
    locks = {b.player_id for b in prefs.conviction_bets if b.active(gameweek) and b.kind == "lock"}
    bans = {b.player_id for b in prefs.conviction_bets if b.active(gameweek) and b.kind == "ban"}
    checks = [locks <= xi, not (bans & xi)]
    if prefs.hit_policy.max_hits is not None:
        checks.append(int(plan.get("hits", 0)) <= prefs.hit_policy.max_hits)
    return sum(checks) / len(checks)
