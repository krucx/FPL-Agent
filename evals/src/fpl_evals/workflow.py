"""Adapter that feeds history-only data through the real Recommendation workflow."""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplResponse
from fpl_agent.llm.router import Router
from fpl_agent.plan import OwnedPlayer, Team
from fpl_agent.plan.projections import recent_minutes_profile
from fpl_agent.prior import build_priors
from fpl_agent.prior_source import select_prior_targets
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


# FPL identity fields that do not change over a season. Every other element field is a
# season-to-date figure or today's status, so the replay rebuilds it from earlier Gameweeks.
_ELEMENT_IDENTITY = (
    "id",
    "code",
    "photo",
    "web_name",
    "first_name",
    "second_name",
    "element_type",
    "team",
    "team_code",
)
# League-table fields of a club, filled in from results the replay must not see.
_TEAM_TABLE = ("played", "win", "draw", "loss", "points", "position", "form")
# Scheduling fields of a Gameweek or fixture that FPL publishes before it is played.
_EVENT_SCHEDULE = ("id", "name", "deadline_time", "deadline_time_epoch")
_FIXTURE_SCHEDULE = (
    "id",
    "code",
    "event",
    "kickoff_time",
    "team_h",
    "team_a",
    "team_h_difficulty",
    "team_a_difficulty",
)
# "estimated" judges availability from earlier matches; "blind" is the round-3 replay assumption.
AVAILABILITY_MODES = ("estimated", "blind")
# Recent team matches used to estimate whether a player will play.
AVAILABILITY_WINDOW = 3


def _snapshot_from_history(
    history: HistoryReplay, *, availability: str = "estimated", prior: bool = False
) -> Snapshot:
    """Rebuild the Snapshot as FPL showed it before the replayed Gameweek's Deadline.

    Only rows from earlier Gameweeks feed player figures. Gameweeks and fixtures from the
    replayed one onwards keep their schedule only. ``availability="estimated"`` estimates each
    player's status and chance of playing from earlier appearances; ``"blind"`` keeps the round-3
    replay's assumption that everyone is fully available. ``prior=True`` adds the early-season
    prior (previous-season history) for the squad and top candidates, as a live Run does.
    """
    if availability not in AVAILABILITY_MODES:
        raise ValueError(f"unknown availability mode: {availability}")
    raw = history.raw
    gameweek = history.gameweek
    bootstrap = dict(raw["bootstrap"])
    bootstrap["events"] = [_event_before(event, gameweek) for event in bootstrap["events"]]
    bootstrap["teams"] = [
        {key: value for key, value in team.items() if key not in _TEAM_TABLE}
        for team in bootstrap.get("teams", [])
    ]
    fixtures = [_fixture_before(fixture, gameweek) for fixture in raw["fixtures"]]
    selected = set(raw.get("candidate_ids", []))
    picks = raw.get("picks_before_gameweek") or {}
    selected.update(int(p["element"]) for p in picks.get("picks", []))
    fixtures_by_id = {
        int(fixture["id"]): fixture for fixture in raw["fixtures"] if fixture.get("id") is not None
    }
    elements = []
    for original in bootstrap["elements"]:
        player_id = int(original["id"])
        if player_id not in selected:
            continue
        rows = sorted(
            (
                row
                for row in raw.get("player_history", {}).get(player_id, [])
                if int(row["round"]) < gameweek
            ),
            key=lambda row: (int(row["round"]), int(row.get("fixture", 0))),
        )
        player = {key: original[key] for key in _ELEMENT_IDENTITY if key in original}
        player["now_cost"] = int(original.get("now_cost", 0)) - int(
            original.get("cost_change_start", 0)
        )
        player.update(_season_to_date(rows))
        minutes_profile = recent_minutes_profile(rows)
        if minutes_profile is not None:
            player["recent_minutes_profile"] = minutes_profile
        if rows:
            last = rows[-1]
            fixture = fixtures_by_id.get(int(last.get("fixture", 0)))
            if fixture is not None:
                player["team"] = int(
                    fixture["team_h"] if last.get("was_home") else fixture["team_a"]
                )
            if last.get("value") is not None:
                player["now_cost"] = int(last["value"])
        status, chance = ("a", 100) if availability == "blind" else _estimated_availability(rows)
        player["status"] = status
        player["chance_of_playing_next_round"] = chance
        player["chance_of_playing_this_round"] = chance
        player["news"] = ""
        elements.append(player)
    bootstrap["elements"] = elements
    now = datetime.now(UTC)
    responses = {
        "/bootstrap-static/": FplResponse("/bootstrap-static/", now, bootstrap),
        "/fixtures/": FplResponse("/fixtures/", now, fixtures),
    }
    snapshot = Snapshot(gameweek, now, responses)
    if prior:
        snapshot = snapshot.with_priors(_replay_priors(snapshot, raw, picks))
    return snapshot


def _replay_priors(snapshot: Snapshot, raw: dict[str, Any], picks: dict[str, Any]) -> Any:
    """Priors for the same players a live Run fetches: the squad and the top candidates."""
    history_past = raw.get("history_past", {})
    squad = {int(p["element"]) for p in picks.get("picks", [])}
    targets = select_prior_targets(snapshot, squad)
    return build_priors(
        snapshot.bootstrap["elements"],
        {pid: history_past[pid] for pid in targets if pid in history_past},
        finished=snapshot.gameweek - 1,
    )


def _event_before(event: dict[str, Any], gameweek: int) -> dict[str, Any]:
    event_id = int(event["id"])
    played = event_id < gameweek
    out = dict(event) if played else {k: event[k] for k in _EVENT_SCHEDULE if k in event}
    out.update(
        finished=played,
        data_checked=played,
        is_previous=event_id == gameweek - 2,
        is_current=event_id == gameweek - 1,
        is_next=event_id == gameweek,
    )
    return out


def _fixture_before(fixture: dict[str, Any], gameweek: int) -> dict[str, Any]:
    event = fixture.get("event")
    if event is not None and int(event) < gameweek:
        return fixture
    out = {key: fixture[key] for key in _FIXTURE_SCHEDULE if key in fixture}
    out.update(finished=False, started=False, team_h_score=None, team_a_score=None)
    return out


def _season_to_date(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Season figures as FPL reported them before the Deadline, from earlier match rows."""
    minutes = sum(int(r.get("minutes", 0)) for r in rows)
    total_points = sum(int(r.get("total_points", 0)) for r in rows)
    recent = rows[-3:]
    played = max(1, minutes / 90)
    return {
        "minutes": minutes,
        "total_points": total_points,
        "clean_sheets": sum(int(r.get("clean_sheets", 0)) for r in rows),
        "starts": sum(int(r.get("starts", 0)) for r in rows),
        "form": str(
            round(sum(int(r.get("total_points", 0)) for r in recent) / max(1, len(recent)), 2)
        ),
        "points_per_game": str(round(total_points / max(1, len(rows)), 2)),
        "expected_goals_per_90": str(
            sum(float(r.get("expected_goals", 0) or 0) for r in rows) / played
        ),
        "expected_assists_per_90": str(
            sum(float(r.get("expected_assists", 0) or 0) for r in rows) / played
        ),
    }


def _estimated_availability(rows: list[dict[str, Any]]) -> tuple[str, int | None]:
    """FPL-style status and chance of playing, estimated from the player's earlier matches.

    A player who played the last match is available. Otherwise the chance is the share of the
    last few matches they played, rounded to FPL's 25% steps, and the status is doubtful, so
    the projection drops them for this Gameweek but not for later ones.
    """
    if not rows or int(rows[-1].get("minutes", 0)) > 0:
        return "a", None
    window = rows[-AVAILABILITY_WINDOW:]
    played = sum(1 for row in window if int(row.get("minutes", 0)) > 0)
    return "d", 25 * round(4 * played / len(window))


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
