"""Load current-season FPL API history for one completed Gameweek."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fpl_agent.fpl_client import FplClient

from fpl_evals.runner import HistoryReplay


def load_gameweek_history(
    client: FplClient, gameweek: int, *, entry_id: int | None = None
) -> HistoryReplay:
    """Read the current season's event and player history; never use Snapshots or prior seasons.

    FPL publishes each player's season history through ``element-summary``. We keep only rows
    through the requested event, while the event's live endpoint supplies realised points and
    minutes. Minutes are the explicit approximation for historical availability.
    """
    if gameweek < 1:
        raise ValueError("Gameweek must be positive")
    bootstrap = client.get("/bootstrap-static/").body
    event = next((e for e in bootstrap["events"] if e.get("id") == gameweek), None)
    if event is None:
        raise ValueError("Gameweek is not in the current season returned by FPL")
    if not event.get("finished") or not event.get("data_checked", True):
        raise ValueError("Gameweek history is not final yet")
    live = client.get(f"/event/{gameweek}/live/").body
    live_elements = live.get("elements", [])
    actual_points = {
        int(item["id"]): int(item["stats"].get("total_points", 0)) for item in live_elements
    }
    minutes = {int(item["id"]): int(item["stats"].get("minutes", 0)) for item in live_elements}
    player_history: dict[int, list[dict[str, Any]]] = {}
    for player in bootstrap["elements"]:
        player_id = int(player["id"])
        body = client.get(f"/element-summary/{player_id}/").body
        # FPL's `history` array is this season; `history_past` and target-GW outcomes are ignored.
        player_history[player_id] = [
            row for row in body.get("history", []) if int(row["round"]) < gameweek
        ]
    fixtures = client.get("/fixtures/").body
    entry_picks = None
    owner_points = None
    if entry_id is not None:
        entry_picks = client.get(f"/entry/{entry_id}/event/{gameweek}/picks/").body
        entry_history = entry_picks.get("entry_history", {})
        if entry_history.get("points") is not None:
            owner_points = int(entry_history["points"])
    season_year = min(
        datetime.fromisoformat(item["deadline_time"]).year for item in bootstrap["events"]
    )
    return HistoryReplay(
        season_year,
        season_year,
        gameweek,
        actual_points,
        minutes,
        raw={
            "bootstrap": bootstrap,
            "fixtures": fixtures,
            "event_live": live,
            "player_history": player_history,
            "entry_picks": entry_picks,
        },
        owner_override_points=owner_points,
    )
