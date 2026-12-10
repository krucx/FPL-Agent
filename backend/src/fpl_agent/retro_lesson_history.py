"""Compare every player's point-in-time Projection and final FPL results."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

from fpl_agent.fpl_client import FplClient
from fpl_agent.history_replay import snapshot_from_history
from fpl_agent.plan import project
from fpl_agent.rules import is_final
from fpl_agent.snapshot import Snapshot, SnapshotStore
from fpl_agent.workflow.lessons import ATTACK_POSITIONS, POSITIONS, LessonEvidence
from fpl_agent.workflow.store import AgentStore


class LessonHistory:
    def __init__(self, data_dir: Path, client: FplClient) -> None:
        self.data_dir = data_dir
        self.client = client
        self._lock = threading.Lock()

    def update(self, bootstrap: dict[str, Any], *, incremental: bool = False) -> None:
        """Fill missing final Gameweeks, including those without an owner's Run or review."""
        events = sorted(bootstrap.get("events", []), key=lambda event: int(event["id"]))
        clubs = {
            int(team["id"]): team["name"] for team in bootstrap.get("teams", []) if "name" in team
        }
        final = [int(event["id"]) for event in events if is_final(event)]
        if not events or not clubs or not bootstrap.get("elements"):
            return
        if not self._lock.acquire(blocking=not incremental):
            return
        try:
            store = AgentStore(self.data_dir / "agent.db")
            season = str(events[0].get("deadline_time", ""))
            store.start_lesson_season(season)
            recorded = store.load_lesson_evidence()
            pending = sorted(set(final) - recorded.keys())
            # The recurring check handles the full backfill. Review generation can catch up
            # a new final Gameweek from its retained Snapshot without a bulk history fetch.
            if incremental and (
                not recorded
                or len(pending) != 1
                or not SnapshotStore(self.data_dir).paths(pending[0])
                or not store.projections_for_lesson(pending[0])
            ):
                return
            if pending:
                self._fill(bootstrap, clubs, store, pending, season)
        finally:
            self._lock.release()

    def _fill(
        self,
        bootstrap: dict[str, Any],
        clubs: dict[int, str],
        store: AgentStore,
        pending: list[int],
        season: str,
    ) -> None:
        snapshots = SnapshotStore(self.data_dir)
        history = None
        # A partial fetch survives a rate limit or restart. Key the scratch data for the latest
        # final Gameweek so a later backfill cannot see a stale set of summaries.
        cache_key = hashlib.sha256(f"{season}:{pending[-1]}".encode()).hexdigest()[:16]
        cache = self.data_dir / "lesson-replay-cache" / cache_key
        for gw in pending:
            live = self.client.get(f"/event/{gw}/live/").body
            saved = store.projections_for_lesson(gw)
            paths = snapshots.paths(gw) if saved else []
            if paths:
                # The saved Run provides the actual pre-Deadline rates and club membership.
                snapshot = snapshots.load(paths[-1])
            else:
                if history is None:
                    history = self.replay_input(bootstrap, cache)
                snapshot = replay_snapshot(gw, history)
            points = {
                pid: projection.by_gameweek[gw]
                for pid, projection in project(
                    snapshot, horizon=1, minutes_from_starts=True
                ).items()
            }
            points.update(saved)
            store.save_lesson_evidence(gw, gameweek_evidence(snapshot, live, clubs, points))
        if cache.exists():
            for path in cache.glob("*.json"):
                path.unlink()
            cache.rmdir()

    def replay_input(self, bootstrap: dict[str, Any], cache: Path) -> dict[str, Any]:
        fixtures = self.client.get("/fixtures/").body
        history = {}
        past = {}
        cache.mkdir(parents=True, exist_ok=True)
        for player in bootstrap["elements"]:
            pid = int(player["id"])
            path = cache / f"{pid}.json"
            if path.exists():
                summary = json.loads(path.read_text())
            else:
                summary = self.client.get(f"/element-summary/{pid}/").body
                temporary = path.with_suffix(".tmp")
                temporary.write_text(json.dumps(summary))
                temporary.replace(path)
            history[pid] = summary.get("history", [])
            past[pid] = summary.get("history_past", [])
        return {
            "bootstrap": bootstrap,
            "fixtures": fixtures,
            "player_history": history,
            "history_past": past,
        }


def replay_snapshot(gw: int, history: dict[str, Any]) -> Snapshot:
    # The entry/admission evidence is fixture membership. Keep debutants in the replay and use
    # the club they were registered with at that deadline, including after a club transfer.
    fixtures = {int(row["id"]): row for row in history["fixtures"]}
    registered = {}
    for pid, rows in history["player_history"].items():
        usable = [
            row for row in rows if int(row["round"]) <= gw and int(row["fixture"]) in fixtures
        ]
        if usable:
            latest = max(usable, key=lambda row: (int(row["round"]), int(row["fixture"])))
            fixture = fixtures[int(latest["fixture"])]
            registered[pid] = int(fixture["team_h"] if latest["was_home"] else fixture["team_a"])

    snapshot = snapshot_from_history(gw, {**history, "candidate_ids": registered}, prior=True)
    for player in snapshot.bootstrap["elements"]:
        player["team"] = registered[player["id"]]
    return snapshot


def _number(row: dict[str, Any], field: str) -> float | None:
    value = row.get(field)
    return None if value in (None, "") else float(value)


def _underlying(
    snapshot: Snapshot, player: dict[str, Any], stats: dict[str, Any]
) -> tuple[float, float, float | None] | None:
    minutes = float(stats.get("minutes", 0))
    if minutes <= 0:
        return None
    if player["element_type"] in ATTACK_POSITIONS:
        xg = _number(stats, "expected_goals")
        xa = _number(stats, "expected_assists")
        if not player.get("minutes") and (prior := snapshot.priors.get(player["id"])):
            rates = (prior.xg_per_90, prior.xa_per_90)
        elif player.get("minutes"):
            rates = (
                _number(player, "expected_goals_per_90"),
                _number(player, "expected_assists_per_90"),
            )
        else:
            return None
        if xg is None or xa is None or rates[0] is None or rates[1] is None:
            return None
        return (rates[0] + rates[1]) * minutes / 90, xg + xa, None

    xgc = _number(stats, "expected_goals_conceded")
    conceded = _number(stats, "goals_conceded")
    rate = _number(player, "expected_goals_conceded_per_90")
    if rate is None or xgc is None or conceded is None:
        return None
    return rate * minutes / 90, xgc, conceded


def gameweek_evidence(
    snapshot: Snapshot,
    live: dict[str, Any],
    clubs: dict[int, str],
    projections: dict[int, float],
) -> list[LessonEvidence]:
    stats = {int(row["id"]): row["stats"] for row in live.get("elements", [])}
    groups: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for player in snapshot.bootstrap["elements"]:
        team, position = int(player["team"]), int(player["element_type"])
        if team in clubs and position in POSITIONS and player["id"] in projections:
            groups[team, position].append(player)

    evidence = []
    for (team, position), players in groups.items():
        expected = sum(projections[player["id"]] for player in players)
        actual = sum(int(stats.get(player["id"], {}).get("total_points", 0)) for player in players)
        underlying = [
            comparison
            for player in players
            if (comparison := _underlying(snapshot, player, stats.get(player["id"], {})))
            is not None
        ]
        delta = None
        if underlying:
            rate = sum(row[0] for row in underlying)
            measured = sum(row[1] for row in underlying)
            if position in ATTACK_POSITIONS:
                delta = measured - rate
            else:
                # Low goals conceded alone can be a lucky clean sheet. Both conceded and
                # expected conceded must be better (or worse) than the pre-Deadline rate.
                actual_delta = rate - sum(row[2] for row in underlying if row[2] is not None)
                expected_delta = rate - measured
                delta = actual_delta if actual_delta * expected_delta > 0 else 0.0
        evidence.append(LessonEvidence(team, clubs[team], position, expected, actual, delta))
    return evidence
