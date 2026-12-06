"""Current-season FPL history source with a local, non-Snapshot response cache."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplClient

from fpl_evals.runner import HistoryReplay

CACHE_TTL_S = 24 * 60 * 60


class FplHistorySource:
    """Read finished current-season history, caching each FPL response under ``data/eval-cache``."""

    def __init__(
        self,
        client: FplClient,
        *,
        cache_dir: Path | None = None,
        candidate_limit_per_position: int | None = None,
        cache_ttl_s: float = CACHE_TTL_S,
        clock: Any = time.time,
    ) -> None:
        if candidate_limit_per_position is not None and candidate_limit_per_position < 1:
            raise ValueError("candidate_limit_per_position must be positive")
        self.client = client
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.candidate_limit = candidate_limit_per_position
        self.cache_ttl_s = cache_ttl_s
        self.clock = clock

    def load(
        self,
        gameweek: int,
        *,
        team_id: int | None = None,
        extra_candidate_ids: Iterable[int] = (),
    ) -> HistoryReplay:
        if gameweek < 1:
            raise ValueError("Gameweek must be positive")
        if team_id is not None and gameweek == 1:
            raise ValueError("Gameweek 1 has no prior squad in current-season FPL history")
        bootstrap = self._get("/bootstrap-static/")
        event = next((e for e in bootstrap["events"] if e.get("id") == gameweek), None)
        if event is None:
            raise ValueError("Gameweek is not in the current season returned by FPL")
        if not event.get("finished") or not event.get("data_checked", True):
            raise ValueError("Gameweek history is not final yet")

        live = self._get(f"/event/{gameweek}/live/")
        live_elements = live.get("elements", [])
        actual_points = {
            int(item["id"]): int(item["stats"].get("total_points", 0)) for item in live_elements
        }
        minutes = {int(item["id"]): int(item["stats"].get("minutes", 0)) for item in live_elements}
        positions = {int(p["id"]): int(p["element_type"]) for p in bootstrap["elements"]}
        prior_picks = None
        target_picks = None
        season_history: list[dict[str, Any]] = []
        target_transfers: list[dict[str, Any]] = []
        transfers_before: list[dict[str, Any]] = []
        owner_points = None
        squad_ids: set[int] = set()
        if team_id is not None:
            season_history = self._get(f"/entry/{team_id}/history/").get("current", [])
            transfers = self._get(f"/entry/{team_id}/transfers/")
            transfers_before = [t for t in transfers if int(t.get("event", 0)) < gameweek]
            target_transfers = [t for t in transfers if int(t.get("event", 0)) == gameweek]
            prior_picks = self._get(f"/entry/{team_id}/event/{gameweek - 1}/picks/")
            # The owner's actual picks are scored against the Plan; never fed to the Snapshot.
            target_picks = self._get(f"/entry/{team_id}/event/{gameweek}/picks/")
            squad_ids = {int(p["element"]) for p in prior_picks.get("picks", [])}
            row = next((e for e in season_history if int(e.get("event", 0)) == gameweek), None)
            if row and row.get("points") is not None:
                owner_points = int(row["points"])

        # Fetch pre-GW histories before building the candidate pool. Using target-GW scores to
        # decide which players the optimiser can see leaks the outcome into the recommendation.
        prior_history: dict[int, list[dict[str, Any]]] = {}
        history_past: dict[int, list[dict[str, Any]]] = {}
        for player_id in sorted(positions):
            body = self._get(f"/element-summary/{player_id}/")
            # Previous seasons: FPL's `history_past`, used only as the early-season prior.
            history_past[player_id] = body.get("history_past", [])
            # `history` is the current season; ignore target and later rounds.
            prior_history[player_id] = [
                row for row in body.get("history", []) if int(row["round"]) < gameweek
            ]
        candidate_ids = sorted(
            set(_top_candidates_from_history(prior_history, positions, self.candidate_limit))
            | {int(player_id) for player_id in extra_candidate_ids}
        )
        player_ids = sorted(set(candidate_ids) | squad_ids)
        player_history = {pid: prior_history.get(pid, []) for pid in player_ids}
        fixtures = self._get("/fixtures/")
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
                "history_past": {pid: history_past.get(pid, []) for pid in player_ids},
                "position_by_player": positions,
                "candidate_ids": candidate_ids,
                "entry_history_current": season_history,
                "transfers_for_gameweek": target_transfers,
                "transfers_before_gameweek": transfers_before,
                "picks_before_gameweek": prior_picks,
                "picks_for_gameweek": target_picks,
            },
            owner_override_points=owner_points,
        )

    def _get(self, path: str) -> Any:
        if self.cache_dir is None:
            return self.client.get(path).body
        self.cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.cache_dir.chmod(0o700)
        key = hashlib.sha256(path.encode()).hexdigest()
        cache_path = self.cache_dir / f"{key}.json"
        if cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text())
                if self.clock() - cached["cached_at"] < self.cache_ttl_s:
                    return cached["body"]
            except (OSError, KeyError, TypeError, json.JSONDecodeError):
                pass
        body = self.client.get(path).body
        temporary = cache_path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"cached_at": self.clock(), "body": body}))
        temporary.chmod(0o600)
        os.replace(temporary, cache_path)
        return body


# The replay source's public name describes its role; keep the FPL-specific spelling too.
HistoryReplaySource = FplHistorySource


def _top_candidates_from_history(
    player_history: dict[int, list[dict[str, Any]]],
    positions: dict[int, int],
    limit_per_position: int | None,
) -> list[int]:
    """Players with earlier matches, optionally only the best recent scorers per position.

    With no limit the replay sees every player, as a live Run does; the optimiser then keeps its
    own candidate pool per position from the projections.
    """
    grouped: dict[int, list[tuple[int, int]]] = {}
    for player_id, rows in player_history.items():
        position = positions.get(int(player_id))
        if position is None or not rows:
            continue
        recent = rows[-3:]
        points = sum(int(row.get("total_points", 0)) for row in recent)
        grouped.setdefault(position, []).append((int(player_id), points))
    return [
        player_id
        for position in sorted(grouped)
        for player_id, _points in sorted(grouped[position], key=lambda item: (-item[1], item[0]))[
            :limit_per_position
        ]
    ]


def load_gameweek_history(
    client: FplClient,
    gameweek: int,
    *,
    entry_id: int | None = None,
    cache_dir: Path | None = None,
    candidate_limit_per_position: int | None = None,
    extra_candidate_ids: Iterable[int] = (),
) -> HistoryReplay:
    """Compatibility function around the reusable FPL history source."""
    return FplHistorySource(
        client,
        cache_dir=cache_dir,
        candidate_limit_per_position=candidate_limit_per_position,
    ).load(gameweek, team_id=entry_id, extra_candidate_ids=extra_candidate_ids)
