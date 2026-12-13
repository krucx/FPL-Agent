"""Adapter that feeds history-only data through the real Recommendation workflow."""

from __future__ import annotations

import json
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fpl_agent.history_replay import snapshot_from_history
from fpl_agent.llm.router import Router
from fpl_agent.plan import OwnedPlayer, Team
from fpl_agent.shortlist import Reaction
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

    def dataset_example(self, history: HistoryReplay) -> dict[str, Any]:
        """Describe the inputs shared by prompt experiments for this Gameweek."""
        snapshot = _snapshot_from_history(history)
        return {
            "input": {
                "season_start_year": history.season_start_year,
                "gameweek": history.gameweek,
                "snapshot": {"bootstrap": snapshot.bootstrap, "fixtures": snapshot.fixtures},
                "pre_run_squad": asdict(_team_from_history(history)),
                "preferences": self.preferences.model_dump(mode="json"),
            },
            "output": {
                "actual_points": {
                    str(pid): points for pid, points in history.actual_points.items()
                },
                "minutes_played": {
                    str(pid): minutes for pid, minutes in history.minutes_played.items()
                },
                "owner_actual_points": history.owner_override_points,
            },
        }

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
                # The live Run curates its cards only when the owner reviews Swipes.
                review_swipes=True,
                now=_before_deadline(snapshot),
            )
            try:
                result = workflow.run()
                if result.status == "paused":
                    result = workflow.submit_swipes(result.run_id, _accept_every_card(result))
                curation = (store.load_player_dataset(result.run_id) or {}).get("curation")
            finally:
                workflow.close()
        if result.status != "done" or result.plan is None:
            failure = (result.failure or {}).get("message", "workflow did not produce a plan")
            raise RuntimeError(f"historical Recommendation workflow failed: {failure}")
        player_ids = {
            *result.plan["starting_xi"],
            *result.plan["bench"],
            *(player.player_id for player in team.players),
        }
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
            projections={
                player_id: projection
                for player_id, projection in (result.projections or {}).items()
                if int(player_id) in player_ids
            },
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
                **_curated_cards(curation),
                **(
                    {"retrospective": str(history.raw["retrospective_output"])}
                    if history.raw.get("retrospective_output")
                    else {}
                ),
            },
        )


def _before_deadline(snapshot: Snapshot) -> Callable[[], datetime]:
    """A clock that starts a day before the replayed Gameweek's Deadline and runs at real speed,
    so a Run resumed after its Swipes is still before that Deadline, not months after it, and
    the LLM time budget counts elapsed time even if the system clock changes."""
    deadline = snapshot.rules.next_deadline
    started_at = (
        deadline - timedelta(days=1)
        if deadline is not None and deadline.tzinfo is not None
        else datetime.now(UTC)
    )
    started = time.monotonic()
    return lambda: started_at + timedelta(seconds=time.monotonic() - started)


def _accept_every_card(run: Any) -> list[Reaction]:
    """Accept every transfer card, so the Plan may buy any of them (only accepted players can
    be bought), and leave bench cards without a preference."""
    return [
        Reaction(
            int(str(card["player_id"])),
            "accept" if card.get("category") == "transfer" else "no_preference",
        )
        for card in run.shortlist
    ]


def _curated_cards(curation: dict[str, Any] | None) -> dict[str, str]:
    """What the shortlist-curation prompt chose, with the query results its reasons cite.

    Cards code picked (the LLM failed or was not configured) are not the prompt's output.
    """
    cards = [c for c in (curation or {}).get("cards", []) if c.get("picked_by") != "code"]
    if not cards:
        return {}
    keys = ("player_id", "name", "team", "position", "category", "reason")
    return {
        "shortlist-curation": json.dumps(
            {
                "cards": [{key: card.get(key) for key in keys} for card in cards],
                "queries": (curation or {}).get("queries", []),
            },
            sort_keys=True,
        )
    }


def _snapshot_from_history(
    history: HistoryReplay, *, availability: str = "estimated", prior: bool = False
) -> Snapshot:
    return snapshot_from_history(
        history.gameweek, history.raw, availability=availability, prior=prior
    )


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
