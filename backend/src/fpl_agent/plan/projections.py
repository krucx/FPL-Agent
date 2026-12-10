"""Projection: expected points per player over the Horizon, from Snapshot data by fixed rules.

A transparent heuristic. Per match: a blend of recent form, season points per game and an
xG/xA/clean-sheet model, scaled by minutes, then by fixture difficulty and home/away for each
fixture in the Gameweek (none = blank, two = double), then by availability from FPL's own
status, chance of playing and news fields.

A few matches say little, so form and points per game are first pulled towards what an average
player of the same position and price scores in the same minutes. The fewer matches behind a
figure, the stronger the pull.

Early in the season the blend leans on a prior: the player's previous-season rates from FPL's own
history (or a position-and-price-band average for a new player). Rates are weighted by
`prior_weight` of the player's own matches so far, so one to seven matches are not trusted on
their own. Minutes follow this season once the club has played a few (`minutes_prior_weight`).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from fpl_agent.prior import PlayerPrior, band_fallback_priors, minutes_prior_weight, prior_weight
from fpl_agent.snapshot import Snapshot

# Heuristic weights. Season scoring (goal and clean-sheet points) is the standard FPL table.
W_FORM, W_PPG, W_MODEL = 0.4, 0.3, 0.3
# Average matches added to those behind form and points per game. Any value from 5 to 100 does about
# as well (docs/evals/projection-spread-gw2-14.md).
AVERAGE_MATCHES = 10.0
FORM_WINDOW = timedelta(days=30)  # FPL averages form over the club's matches of the last 30 days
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
    snap: Snapshot,
    horizon: int = 5,
    risk_aversion: float = 0.0,
    *,
    use_prior: bool = True,
    minutes_from_starts: bool = False,
    team_strength: bool = False,
    strength_blend_weight: float = 0.5,
) -> dict[int, Projection]:
    if not 0.0 <= strength_blend_weight <= 1.0:
        raise ValueError("strength_blend_weight must be between 0 and 1")
    gws = horizon_gameweeks(snap, horizon)
    fixtures = _fixtures_by_team(snap.fixtures, set(gws))
    teams = {int(team["id"]): team for team in snap.bootstrap.get("teams", [])}
    strength_means = _strength_means(teams.values()) if team_strength else {}
    strength_bounds = _strength_bounds(snap.fixtures) if team_strength else (1.0, 1.0)
    minutes_profiles = _minutes_profiles_from_snapshot(snap) if minutes_from_starts else {}
    finished = sum(1 for e in snap.bootstrap["events"] if e.get("finished"))
    elements = snap.bootstrap["elements"]
    averages = band_fallback_priors(elements, finished=finished, ids=[p["id"] for p in elements])
    form_matches = _form_matches(snap)
    out: dict[int, Projection] = {}
    for p in elements:
        average = averages.get(p["id"])
        non_clean_sheet, clean_sheet = _per_match_components(
            p,
            finished,
            snap.priors.get(p["id"]) if use_prior else None,
            minutes_from_starts=minutes_from_starts,
            minutes_profile=p.get("recent_minutes_profile") or minutes_profiles.get(p["id"]),
            average_per_90=average.points_per_90 if average else None,
            form_matches=form_matches[p["team"]],
        )
        by_gw: dict[int, float] = {}
        for i, gw in enumerate(gws):
            avail = _availability(p, first=(i == 0)) ** (1.0 + risk_aversion)
            factors = [
                (
                    _fixture_factor_with_strength(
                        home,
                        difficulty,
                        int(p["team"]),
                        opponent,
                        teams,
                        strength_means,
                        strength_bounds,
                        strength_blend_weight,
                        attack=True,
                    ),
                    _fixture_factor_with_strength(
                        home,
                        difficulty,
                        int(p["team"]),
                        opponent,
                        teams,
                        strength_means,
                        strength_bounds,
                        strength_blend_weight,
                        attack=False,
                    ),
                )
                if team_strength
                else (_fixture_factor(home, difficulty), _fixture_factor(home, difficulty))
                for home, difficulty, opponent in fixtures.get((p["team"], gw), [])
            ]
            by_gw[gw] = (
                sum(
                    non_clean_sheet * attack_factor + clean_sheet * defence_factor
                    for attack_factor, defence_factor in factors
                )
                * avail
            )
        out[p["id"]] = Projection(p["id"], by_gw, _availability(p, first=True))
    return out


def _fixtures_by_team(
    fixtures: list[dict[str, Any]], gws: set[int]
) -> dict[tuple[int, int], list[tuple[bool, int, int]]]:
    by: dict[tuple[int, int], list[tuple[bool, int, int]]] = {}
    for f in fixtures:
        gw = f.get("event")
        if gw not in gws:
            continue
        by.setdefault((f["team_h"], gw), []).append(
            (True, f["team_h_difficulty"], int(f["team_a"]))
        )
        by.setdefault((f["team_a"], gw), []).append(
            (False, f["team_a_difficulty"], int(f["team_h"]))
        )
    return by


def _form_matches(snap: Snapshot) -> Counter[int]:
    """Matches behind each club's form: those of earlier Gameweeks in the last 30 days."""
    deadline = next(
        e["deadline_time"] for e in snap.bootstrap["events"] if e["id"] == snap.gameweek
    )
    since = datetime.fromisoformat(deadline) - FORM_WINDOW
    return Counter(
        team
        for f in snap.fixtures
        if f.get("event") and f["event"] < snap.gameweek and f.get("kickoff_time")
        if datetime.fromisoformat(f["kickoff_time"]) >= since
        for team in (f["team_h"], f["team_a"])
    )


def _fixture_factor(home: bool, difficulty: int) -> float:
    return (1.0 + DIFFICULTY_STEP * (3 - difficulty)) * (HOME_FACTOR if home else AWAY_FACTOR)


def _num(p: dict[str, Any], key: str) -> float:
    v = p.get(key)
    return float(v) if v not in (None, "") else 0.0


def _per_match(p: dict[str, Any], finished: int, *, minutes_from_starts: bool = False) -> float:
    non_clean_sheet, clean_sheet = _per_match_components(
        p, finished, minutes_from_starts=minutes_from_starts
    )
    return non_clean_sheet + clean_sheet


def _per_match_components(
    p: dict[str, Any],
    finished: int,
    prior: PlayerPrior | None = None,
    *,
    minutes_from_starts: bool,
    minutes_profile: dict[str, float] | None = None,
    average_per_90: float | None = None,
    form_matches: int = 0,
) -> tuple[float, float]:
    pos = p["element_type"]
    minutes = _num(p, "minutes")
    share = min(1.0, minutes / (90.0 * finished)) if finished else 1.0
    profile = minutes_profile
    if minutes_from_starts and finished >= 2 and isinstance(profile, dict):
        start_rate = float(profile.get("start_rate", 0.0))
        sub_rate = float(profile.get("sub_rate", 0.0))
        start_minutes = float(profile.get("start_minutes", 0.0))
        sub_minutes = float(profile.get("sub_minutes", 0.0))
        # A start and a substitute appearance have different appearance and clean-sheet odds.
        share = min(1.0, (start_rate * start_minutes + sub_rate * sub_minutes) / 90.0)
        start_60 = float(profile.get("start_60_rate", 0.0))
        sub_60 = float(profile.get("sub_60_rate", 0.0))
        clean_sheet_exposure = start_rate * start_60 + sub_rate * sub_60
        # One point for playing and one more for reaching 60 minutes.
        appearance = (start_rate + sub_rate) + clean_sheet_exposure
    else:
        appearance = APPEARANCE_POINTS * share
        clean_sheet_exposure = share
    games90 = max(minutes / 90.0, 1.0)
    clean_sheet_rate = _num(p, "clean_sheets") / games90
    form, ppg = _num(p, "form"), _num(p, "points_per_game")
    xg, xa = _num(p, "expected_goals_per_90"), _num(p, "expected_assists_per_90")
    if average_per_90 is not None:
        average = average_per_90 * share
        form = _pull(form, average, form_matches)
        ppg = _pull(ppg, average, minutes / 90.0)
    if prior is not None:
        w = prior_weight(minutes / 90.0)
        share = _blend(share, prior.minutes_share, minutes_prior_weight(finished))
        # Points expected in the minutes he now plays: no minutes, no points from last season.
        expected = prior.points_per_90 * share
        form, ppg = _blend(form, expected, w), _blend(ppg, expected, w)
        if prior.xg_per_90 is not None:
            xg = _blend(xg, prior.xg_per_90, w)
        if prior.xa_per_90 is not None:
            xa = _blend(xa, prior.xa_per_90, w)
    if not minutes_from_starts or finished < 2 or not isinstance(profile, dict):
        appearance = APPEARANCE_POINTS * share
        clean_sheet_exposure = share
    attacking_model = (xg * GOAL_POINTS[pos] + xa * ASSIST_POINTS) * share + appearance
    defensive_model = clean_sheet_rate * CLEAN_SHEET_POINTS[pos] * clean_sheet_exposure
    base = W_FORM * form + W_PPG * ppg
    return base + W_MODEL * attacking_model, W_MODEL * defensive_model


def _pull(figure: float, average: float, matches: float) -> float:
    """The figure after adding `AVERAGE_MATCHES` average matches to the ones behind it."""
    return _blend(figure, average, AVERAGE_MATCHES / (AVERAGE_MATCHES + matches))


def _blend(season: float, prior: float, weight: float) -> float:
    return (1.0 - weight) * season + weight * prior


def recent_minutes_profile(rows: list[dict[str, Any]]) -> dict[str, float] | None:
    """Return the recency-weighted start/substitute profile from earlier match rows."""
    if len({int(row["round"]) for row in rows}) < 2:
        return None
    recent = rows[-5:]
    weights = list(range(1, len(recent) + 1))
    total_weight = sum(weights)
    start_cases = [
        (weight, row)
        for weight, row in zip(weights, recent, strict=True)
        if int(row.get("starts", 0)) > 0
    ]
    sub_cases = [
        (weight, row)
        for weight, row in zip(weights, recent, strict=True)
        if int(row.get("starts", 0)) == 0 and int(row.get("minutes", 0)) > 0
    ]
    start_weight = sum(weight for weight, _ in start_cases)
    sub_weight = sum(weight for weight, _ in sub_cases)
    return {
        "start_rate": start_weight / total_weight,
        "sub_rate": sub_weight / total_weight,
        "start_minutes": (
            sum(weight * int(row.get("minutes", 0)) for weight, row in start_cases) / start_weight
            if start_weight
            else 0.0
        ),
        "sub_minutes": (
            sum(weight * int(row.get("minutes", 0)) for weight, row in sub_cases) / sub_weight
            if sub_weight
            else 0.0
        ),
        "start_60_rate": (
            sum(weight for weight, row in start_cases if int(row.get("minutes", 0)) >= 60)
            / start_weight
            if start_weight
            else 0.0
        ),
        "sub_60_rate": (
            sum(weight for weight, row in sub_cases if int(row.get("minutes", 0)) >= 60)
            / sub_weight
            if sub_weight
            else 0.0
        ),
    }


def _minutes_profiles_from_snapshot(snap: Snapshot) -> dict[int, dict[str, float]]:
    events = sorted(
        int(event["id"])
        for event in snap.bootstrap["events"]
        if event.get("finished")
        and event.get("data_checked", True)
        and int(event["id"]) < snap.gameweek
    )[-5:]
    rows_by_player: dict[int, list[dict[str, Any]]] = {}
    for gameweek in events:
        response = snap.responses.get(f"/event/{gameweek}/live/")
        if response is None:
            continue
        for player in response.body.get("elements", []):
            player_id = int(player["id"])
            stats = player.get("stats", {})
            rows_by_player.setdefault(player_id, []).append(
                {
                    "round": gameweek,
                    "minutes": int(stats.get("minutes", 0)),
                    "starts": int(stats.get("starts", 0)),
                }
            )
    return {
        player_id: profile
        for player_id, rows in rows_by_player.items()
        if (profile := recent_minutes_profile(rows)) is not None
    }


_STRENGTH_FIELDS = (
    "strength_attack_home",
    "strength_attack_away",
    "strength_defence_home",
    "strength_defence_away",
)


def _strength_means(teams: Any) -> dict[str, float]:
    values = list(teams)
    means = {}
    for field in _STRENGTH_FIELDS:
        observed = [
            float(team.get(field) or 0) for team in values if float(team.get(field) or 0) > 0
        ]
        means[field] = sum(observed) / len(observed) if observed else 0.0
    return means


def _strength_bounds(fixtures: list[dict[str, Any]]) -> tuple[float, float]:
    difficulties = [
        int(f[key])
        for f in fixtures
        for key in ("team_h_difficulty", "team_a_difficulty")
        if f.get(key) is not None
    ]
    if not difficulties:
        return (1.0, 1.0)
    factors = [1.0 + DIFFICULTY_STEP * (3 - difficulty) for difficulty in difficulties]
    return min(factors), max(factors)


def _strength_factor(
    own: dict[str, Any],
    opponent: dict[str, Any],
    home: bool,
    means: dict[str, float],
    bounds: tuple[float, float],
    *,
    attack: bool,
) -> float:
    venue = "home" if home else "away"
    other_venue = "away" if home else "home"
    if attack:
        own_field = f"strength_attack_{venue}"
        opp_field = f"strength_defence_{other_venue}"
        own_mean, opp_mean = means[own_field], means[opp_field]
        values = float(own.get(own_field) or 0), float(opponent.get(opp_field) or 0)
        ratio = (values[0] / own_mean) * (opp_mean / values[1]) if all(values) else 1.0
    else:
        own_field = f"strength_defence_{venue}"
        opp_field = f"strength_attack_{other_venue}"
        own_mean, opp_mean = means[own_field], means[opp_field]
        values = float(own.get(own_field) or 0), float(opponent.get(opp_field) or 0)
        ratio = (values[0] / own_mean) * (opp_mean / values[1]) if all(values) else 1.0
    return min(bounds[1], max(bounds[0], ratio))


def _fixture_factor_with_strength(
    home: bool,
    difficulty: int,
    team_id: int,
    opponent_id: int,
    teams: dict[int, dict[str, Any]],
    means: dict[str, float],
    bounds: tuple[float, float],
    weight: float,
    *,
    attack: bool,
) -> float:
    own, opponent = teams.get(team_id, {}), teams.get(opponent_id, {})
    difficulty_factor = 1.0 + DIFFICULTY_STEP * (3 - difficulty)
    strength = _strength_factor(own, opponent, home, means, bounds, attack=attack)
    blended = (1.0 - weight) * difficulty_factor + weight * strength
    return blended * (HOME_FACTOR if home else AWAY_FACTOR)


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
