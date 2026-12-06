"""Projection: expected points per player over the Horizon, from Snapshot data by fixed rules.

A transparent heuristic. Per match: a blend of recent form, season points per game and an
xG/xA/clean-sheet model, scaled by minutes, then by fixture difficulty and home/away for each
fixture in the Gameweek (none = blank, two = double), then by availability from FPL's own
status, chance of playing and news fields.

Early in the season the blend leans on a prior: the player's previous-season rates from FPL's own
history (or a position-and-price-band average for a new player), weighted by `prior_weight` of
the matches played so far, so one to seven matches are not trusted on their own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fpl_agent.prior import PlayerPrior, prior_weight
from fpl_agent.snapshot import Snapshot

# Heuristic weights. Season scoring (goal and clean-sheet points) is the standard FPL table.
W_FORM, W_PPG, W_MODEL = 0.4, 0.3, 0.3
GOAL_POINTS = {1: 10.0, 2: 6.0, 3: 5.0, 4: 4.0}
ASSIST_POINTS = 3.0
CLEAN_SHEET_POINTS = {1: 4.0, 2: 4.0, 3: 1.0, 4: 0.0}
APPEARANCE_POINTS = 2.0
DIFFICULTY_STEP = 0.12  # per difficulty point away from the neutral 3
HOME_FACTOR, AWAY_FACTOR = 1.06, 0.94


@dataclass(frozen=True)
class Projection:
    player_id: int
    by_gameweek: dict[int, float]
    chance: float  # chance of playing the next Gameweek, 0..1

    @property
    def total(self) -> float:
        return sum(self.by_gameweek.values())


def horizon_gameweeks(snap: Snapshot, horizon: int) -> list[int]:
    last = max(e["id"] for e in snap.bootstrap["events"])
    return list(range(snap.gameweek, min(snap.gameweek + horizon, last + 1)))


def project(
    snap: Snapshot, horizon: int = 5, risk_aversion: float = 0.0, *, use_prior: bool = True
) -> dict[int, Projection]:
    gws = horizon_gameweeks(snap, horizon)
    fixtures = _fixtures_by_team(snap.fixtures, set(gws))
    finished = sum(1 for e in snap.bootstrap["events"] if e.get("finished"))
    out: dict[int, Projection] = {}
    for p in snap.bootstrap["elements"]:
        per_match = _per_match(p, finished, snap.priors.get(p["id"]) if use_prior else None)
        by_gw: dict[int, float] = {}
        for i, gw in enumerate(gws):
            avail = _availability(p, first=(i == 0)) ** (1.0 + risk_aversion)
            factor = sum(_fixture_factor(h, d) for h, d in fixtures.get((p["team"], gw), []))
            by_gw[gw] = per_match * factor * avail
        out[p["id"]] = Projection(p["id"], by_gw, _availability(p, first=True))
    return out


def _fixtures_by_team(
    fixtures: list[dict[str, Any]], gws: set[int]
) -> dict[tuple[int, int], list[tuple[bool, int]]]:
    by: dict[tuple[int, int], list[tuple[bool, int]]] = {}
    for f in fixtures:
        gw = f.get("event")
        if gw not in gws:
            continue
        by.setdefault((f["team_h"], gw), []).append((True, f["team_h_difficulty"]))
        by.setdefault((f["team_a"], gw), []).append((False, f["team_a_difficulty"]))
    return by


def _fixture_factor(home: bool, difficulty: int) -> float:
    return (1.0 + DIFFICULTY_STEP * (3 - difficulty)) * (HOME_FACTOR if home else AWAY_FACTOR)


def _num(p: dict[str, Any], key: str) -> float:
    v = p.get(key)
    return float(v) if v not in (None, "") else 0.0


def _per_match(p: dict[str, Any], finished: int, prior: PlayerPrior | None = None) -> float:
    pos = p["element_type"]
    minutes = _num(p, "minutes")
    share = min(1.0, minutes / (90.0 * finished)) if finished else 1.0
    games90 = max(minutes / 90.0, 1.0)
    clean_sheet_rate = _num(p, "clean_sheets") / games90
    form, ppg = _num(p, "form"), _num(p, "points_per_game")
    xg, xa = _num(p, "expected_goals_per_90"), _num(p, "expected_assists_per_90")
    if prior is not None:
        w = prior_weight(minutes / 90.0)
        form, ppg = _blend(form, prior.points_per_90, w), _blend(ppg, prior.points_per_90, w)
        share = _blend(share, prior.minutes_share, w)
        if prior.xg_per_90 is not None:
            xg = _blend(xg, prior.xg_per_90, w)
        if prior.xa_per_90 is not None:
            xa = _blend(xa, prior.xa_per_90, w)
    model = (
        xg * GOAL_POINTS[pos]
        + xa * ASSIST_POINTS
        + clean_sheet_rate * CLEAN_SHEET_POINTS[pos]
        + APPEARANCE_POINTS
    ) * share
    return W_FORM * form + W_PPG * ppg + W_MODEL * model


def _blend(season: float, prior: float, weight: float) -> float:
    return (1.0 - weight) * season + weight * prior


def _availability(p: dict[str, Any], *, first: bool) -> float:
    """Chance the player plays, from FPL's status and chance fields (never from news text)."""
    status = p.get("status", "a")
    chance = p.get("chance_of_playing_next_round")
    known = None if chance is None else chance / 100.0
    if status in ("u", "n"):
        return 0.0
    if status in ("i", "s"):
        return 0.0 if known is None else known  # no return date in the data: stay out
    if status == "d":
        return (0.5 if known is None else known) if first else 1.0
    return 1.0 if known is None else (known if first else 1.0)
