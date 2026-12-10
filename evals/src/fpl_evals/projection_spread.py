"""Are high Projections too high and low ones too low, and does a simple correction help?

Each candidate has one value. The candidates and the values tried were fixed before any result was
seen. A value is chosen on some Gameweeks and scored on others, never on its own.

A candidate passes only if, with last season's prior both on and off, its squared error is lower in
most of the Gameweeks it was not chosen on, and captains, rank order and replayed Plans are no worse.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, replace
from datetime import datetime
from math import sqrt
from pathlib import Path
from statistics import correlation, fmean, stdev
from typing import Any
from unittest.mock import patch

from fpl_agent.fpl_client import FplClient
from fpl_agent.history_replay import FORM_WINDOW
from fpl_agent.plan import project, projections
from fpl_agent.prior import band_fallback_priors
from fpl_agent.retro_lesson_history import LessonHistory, replay_snapshot
from fpl_agent.rules import is_final
from fpl_agent.snapshot import Snapshot

from fpl_evals.projection_accuracy import POSITIONS

LAST_CHOICE_GAMEWEEK = 8  # values are chosen on GW2-8 and tested on GW9 on, as in round 4
LIKELY_STARTER_MINUTES = 60


@dataclass(frozen=True)
class Setting:
    candidate: str
    value: float = 0.0

    def __str__(self) -> str:
        return self.candidate if self == CURRENT else f"{self.candidate} {self.value:g}"


CURRENT = Setting("Current")
_FORM_AND_PPG = projections.W_FORM + projections.W_PPG
# Less form: the weight of form; points per game takes the rest of their 0.7.
# More model: the weight of minutes, xG, xA and clean sheets; form and points per game keep 4:3.
# Pull to average: how many average matches are added to the matches behind form and points per game.
# Less form, and pull: form at 0.2, then the pull.
CANDIDATES: dict[str, tuple[float, ...]] = {
    "Less form": (0.3, 0.2, 0.1, 0.0),
    "More model": (0.4, 0.5, 0.6, 0.7),
    "Pull to average": (2, 5, 10, 20),
    "Less form, and pull": (2, 5, 10, 20),
}
SETTINGS = [Setting(name, value) for name, values in CANDIDATES.items() for value in values]


@dataclass(frozen=True)
class Player:
    gameweek: int
    id: int
    position: int
    price: int
    expected_minutes: float
    points: int
    projected: dict[Setting, float]


def pulled_to_average(snapshot: Snapshot, strength: float) -> Snapshot:
    """Form and points per game pulled to what an average player would score in the same minutes.

    The average is points per 90 at the player's position and price band this season. The pull is
    `strength / (strength + matches)`: the matches played behind points per game, and the club's
    matches of the last 30 days behind form.
    """
    elements = snapshot.bootstrap["elements"]
    events = snapshot.bootstrap["events"]
    finished = sum(bool(event.get("finished")) for event in events)
    averages = band_fallback_priors(elements, finished=finished, ids=[p["id"] for p in elements])
    deadline = next(
        datetime.fromisoformat(e["deadline_time"]) for e in events if e["id"] == snapshot.gameweek
    )
    recent: dict[int, int] = defaultdict(int)
    for fixture in snapshot.fixtures:
        if (fixture.get("event") or snapshot.gameweek) < snapshot.gameweek and (
            "kickoff_time" not in fixture
            or datetime.fromisoformat(fixture["kickoff_time"]) >= deadline - FORM_WINDOW
        ):
            recent[fixture["team_h"]] += 1
            recent[fixture["team_a"]] += 1
    profiles = projections._minutes_profiles_from_snapshot(snapshot)

    def pulled(player: dict[str, Any]) -> dict[str, Any]:
        average = averages.get(player["id"])
        if average is None:
            return player
        played = float(player["minutes"]) / 90
        target = average.points_per_90 * _share(player, finished, profiles)

        def pull(figure: str, matches: float) -> float:
            return (matches * float(player[figure]) + strength * target) / (matches + strength)

        return player | {
            "form": pull("form", recent[player["team"]]),
            "points_per_game": pull("points_per_game", played),
        }

    path = "/bootstrap-static/"
    body = snapshot.bootstrap | {"elements": [pulled(player) for player in elements]}
    response = replace(snapshot.responses[path], body=body)
    return replace(snapshot, responses=snapshot.responses | {path: response})


def _share(player: dict[str, Any], finished: int, profiles: dict[int, dict[str, float]]) -> float:
    """The share of 90 minutes the Projection expects the player to get when available."""
    if profile := player.get("recent_minutes_profile") or profiles.get(player["id"]):
        minutes = sum(profile[f"{k}_rate"] * profile[f"{k}_minutes"] for k in ("start", "sub"))
        return min(1.0, minutes / 90)
    return min(1.0, float(player["minutes"]) / (90 * max(1, finished)))


def weights(setting: Setting) -> dict[str, float]:
    if setting.candidate == "More model":
        rest = (1 - setting.value) / _FORM_AND_PPG
        return {
            "W_FORM": projections.W_FORM * rest,
            "W_PPG": projections.W_PPG * rest,
            "W_MODEL": setting.value,
        }
    form = {"Less form": setting.value, "Less form, and pull": 0.2}.get(setting.candidate)
    return {} if form is None else {"W_FORM": form, "W_PPG": _FORM_AND_PPG - form}


def project_with(snapshot: Snapshot, setting: Setting, *, prior: bool = False) -> dict[int, float]:
    if "pull" in setting.candidate.lower():
        snapshot = pulled_to_average(snapshot, setting.value)
    changed = weights(setting)
    with patch.multiple(projections, **changed) if changed else nullcontext():
        found = project(
            snapshot, horizon=1, use_prior=prior, minutes_from_starts=True, team_strength=True
        )
    return {pid: projection.by_gameweek[snapshot.gameweek] for pid, projection in found.items()}


def players_for(snapshot: Snapshot, live: dict[str, Any], *, prior: bool) -> list[Player]:
    """Every player now projected above 0, with each setting's Projection and the final points."""
    gw = snapshot.gameweek
    projected = {s: project_with(snapshot, s, prior=prior) for s in (CURRENT, *SETTINGS)}
    points = {int(row["id"]): int(row["stats"]["total_points"]) for row in live["elements"]}
    matches = projections._fixtures_by_team(snapshot.fixtures, {gw})
    profiles = projections._minutes_profiles_from_snapshot(snapshot)
    finished = sum(bool(event.get("finished")) for event in snapshot.bootstrap["events"])
    return [
        Player(
            gw,
            p["id"],
            p["element_type"],
            p["now_cost"],
            90
            * _share(p, finished, profiles)
            * projections._availability(p, first=True)
            * len(matches.get((p["team"], gw), [])),
            points.get(p["id"], 0),
            {setting: values[p["id"]] for setting, values in projected.items()},
        )
        for p in snapshot.bootstrap["elements"]
        if projected[CURRENT][p["id"]] > 0
    ]


def replay(
    client: FplClient, cache: Path, *, prior: bool, gameweeks: Iterable[int] | None = None
) -> list[Player]:
    bootstrap = client.get("/bootstrap-static/").body
    final = [int(event["id"]) for event in bootstrap["events"] if is_final(event)]
    wanted = set(gameweeks or final) - {1}  # nothing has been played before GW1
    chosen = [gw for gw in final if gw in wanted]
    if not chosen:
        raise ValueError("none of these Gameweeks has final results yet")
    raw = LessonHistory(cache, client).replay_input(bootstrap, cache / f"gw{final[-1]}")
    return [
        player
        for gw in chosen
        for player in players_for(
            replay_snapshot(gw, raw), client.get(f"/event/{gw}/live/").body, prior=prior
        )
    ]


def squared_error(rows: Sequence[Player], setting: Setting) -> float:
    return fmean((row.projected[setting] - row.points) ** 2 for row in rows)


def choose(rows: Sequence[Player], settings: Sequence[Setting]) -> Setting:
    return min(settings, key=lambda setting: squared_error(rows, setting))


def held_out(rows: Sequence[Player], settings: Sequence[Setting]) -> dict[int, Setting]:
    """For each Gameweek, the setting the other Gameweeks choose."""
    return {
        gw: choose([r for r in rows if r.gameweek != gw], settings)
        for gw in sorted({r.gameweek for r in rows})
    }


def calibration_slope(rows: Sequence[Player], setting: Setting) -> float:
    """Actual points gained per projected point: below 1 when Projections are too spread out."""
    values = [row.projected[setting] for row in rows]
    middle, actual = fmean(values), fmean(row.points for row in rows)
    return sum((v - middle) * (r.points - actual) for v, r in zip(values, rows, strict=True)) / sum(
        (v - middle) ** 2 for v in values
    )


def by_gameweek(rows: Sequence[Player]) -> list[list[Player]]:
    return [[r for r in rows if r.gameweek == gw] for gw in sorted({r.gameweek for r in rows})]


def _ranks(values: Sequence[float]) -> list[float]:
    ordered = sorted(values)
    first = {value: i for i, value in reversed(list(enumerate(ordered)))}
    last = {value: i for i, value in enumerate(ordered)}
    return [(first[value] + last[value]) / 2 for value in values]


def rank_order(rows: Sequence[Player], setting: Setting) -> float:
    """Spearman correlation of Projections with points, averaged over the Gameweeks."""
    return fmean(
        correlation(_ranks([r.projected[setting] for r in week]), _ranks([r.points for r in week]))
        for week in by_gameweek(rows)
    )


def top_points(rows: Sequence[Player], setting: Setting, count: int) -> float:
    """Mean points of each Gameweek's `count` highest Projections; 1 is the best captain."""
    return fmean(
        r.points
        for week in by_gameweek(rows)
        for r in sorted(week, key=lambda r: (-r.projected[setting], r.id))[:count]
    )


_BANDS = ((0, "under 2"), (2, "2 to 3"), (3, "3 to 4"), (4, "4 to 5"), (5, "5 or more"))
_PRICES = ((0, "under £5.0m"), (50, "£5.0m to £7.4m"), (75, "£7.5m or more"))


def _errors(rows: Sequence[Player], value: Callable[[Player], float]) -> dict[str, float]:
    gaps = [value(r) - r.points for r in rows]
    return {
        "bias": fmean(gaps),
        "rmse": sqrt(fmean(g**2 for g in gaps)),
        "mae": fmean(map(abs, gaps)),
    }


def _versus_current(rows: Sequence[Player], value: Callable[[Player], float]) -> str:
    """Gameweeks with a lower squared error than the current Projection, and the paired t."""
    changes = [
        fmean((value(r) - r.points) ** 2 - (r.projected[CURRENT] - r.points) ** 2 for r in week)
        for week in by_gameweek(rows)
    ]
    text = f"{sum(change < 0 for change in changes)} of {len(changes)}"
    if len(changes) > 1 and (spread := stdev(changes)):
        text += f" (t {fmean(changes) / (spread / sqrt(len(changes))):.1f})"
    return text


def _likely_starters(rows: Sequence[Player]) -> list[Player]:
    return [r for r in rows if r.expected_minutes >= LIKELY_STARTER_MINUTES]


def _setting_table(rows: Sequence[Player], settings: Iterable[Setting]) -> list[str]:
    starters = _likely_starters(rows)
    lines = [
        (
            "| Projection | RMSE | MAE | Bias | Slope | Gameweeks better | Starters: slope "
            "| Starters: rank order | Captain | Top 5 | Top 20 |"
        ),
        "|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|",
    ]
    for s in settings:
        e = _errors(rows, lambda r, s=s: r.projected[s])  # type: ignore[misc]
        better = "" if s == CURRENT else _versus_current(rows, lambda r, s=s: r.projected[s])  # type: ignore[misc]
        tops = " | ".join(f"{top_points(rows, s, count):.2f}" for count in (1, 5, 20))
        lines.append(
            f"| {s} | {e['rmse']:.3f} | {e['mae']:.3f} | {e['bias']:+.2f} "
            f"| {calibration_slope(rows, s):.2f} | {better} | {calibration_slope(starters, s):.2f} "
            f"| {rank_order(starters, s):.3f} | {tops} |"
        )
    return lines


def _band(value: float, bands: Sequence[tuple[float, str]]) -> str:
    return next(name for low, name in reversed(bands) if value >= low)


def _bias_table(rows: Sequence[Player], settings: Sequence[Setting]) -> list[str]:
    """Bias by group. Each Projection is banded by itself, so no band is picked by another's luck."""
    starters = _likely_starters(rows)
    groups: list[tuple[str, Sequence[Player], Callable[[Player, Setting], bool]]] = [
        *(
            (f"Projected {name}", rows, lambda r, s, n=name: _band(r.projected[s], _BANDS) == n)
            for _, name in _BANDS
        ),
        *(
            (name, rows, lambda r, _, p=position: r.position == p)
            for position, name in POSITIONS.items()
        ),
        *(
            (f"Likely starters {name}", starters, lambda r, _, n=name: _band(r.price, _PRICES) == n)
            for _, name in _PRICES
        ),
    ]
    lines = [
        "| Players | " + " | ".join(f"{s}" for s in settings) + " |",
        "|---|" + "---:|" * len(settings),
    ]
    for label, pool, belongs in groups:
        cells = []
        for s in settings:
            members = [r for r in pool if belongs(r, s)]
            gaps = [r.projected[s] - r.points for r in members]
            cells.append(f"{fmean(gaps):+.2f} (N {len(gaps)})" if gaps else "—")
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    return lines


def report(rows: Sequence[Player]) -> str:
    earlier = [r for r in rows if r.gameweek <= LAST_CHOICE_GAMEWEEK]
    later = [r for r in rows if r.gameweek > LAST_CHOICE_GAMEWEEK]
    if not earlier or not later:
        raise ValueError(f"Gameweeks are needed both up to and after GW{LAST_CHOICE_GAMEWEEK}")
    families = {name: [s for s in SETTINGS if s.candidate == name] for name in CANDIDATES}
    chosen = [choose(earlier, settings) for settings in families.values()]
    left_out = [
        "| Candidate | RMSE now | RMSE | Gameweeks better | Values chosen |",
        "|---|---:|---:|---|---|",
    ]
    for name, settings in {**families, "Best of all": SETTINGS}.items():
        picks = held_out(rows, settings)
        value = lambda r, picks=picks: r.projected[picks[r.gameweek]]
        left_out.append(
            f"| {name} | {sqrt(squared_error(rows, CURRENT)):.3f} "
            f"| {_errors(rows, value)['rmse']:.3f} | {_versus_current(rows, value)} "
            f"| {', '.join(dict.fromkeys(str(s) for s in picks.values()))} |"
        )
    return "\n".join(
        [
            f"### Chosen up to GW{LAST_CHOICE_GAMEWEEK}, tested on later Gameweeks",
            "",
            f"The earlier Gameweeks prefer {choose(earlier, SETTINGS)} of all settings.",
            "",
            *_setting_table(later, [CURRENT, *chosen]),
            "",
            "### One Gameweek left out at a time",
            "",
            *left_out,
            "",
            "### Bias on the later Gameweeks",
            "",
            *_bias_table(later, [CURRENT, *chosen]),
            "",
            "### Every value, all Gameweeks",
            "",
            *_setting_table(rows, [CURRENT, *SETTINGS]),
        ]
    )
