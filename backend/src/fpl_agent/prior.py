"""Early-season prior: what a player did last season, used to steady a few-match sample.

Source: FPL's own `history_past` in the element summary (decision D2, round 4); no other source.
Previous-season data is used only here, never to replay old seasons. The prior is a pair of
per-player rates (points and minutes share) plus optional xG/xA per 90. The projection blends it
with this season's figures; the weight falls as matches played rise (`prior_weight`).

Last season's minutes are the size of the sample behind its rates, so rates from few minutes are
pulled toward the position and price band average (`PRIOR_MINUTES`). Last season says nothing
about who plays after a few matches, so its minutes share fades out (`minutes_prior_weight`).

A player with no history (new to the league) gets the average of this season's players at the
same position and price band instead (`band_fallback_priors`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any

# Matches played at which this season and the prior weigh the same (weight 0.5). Chosen as the
# point where form (the last 3 to 5 matches) stops being mostly noise; the paired replay judges it.
PRIOR_STRENGTH = 5.0
# Last season's minutes (ten matches) at which a player's own rates and the band average weigh
# the same. A round value, not tuned (docs/evals/live-prior.md).
PRIOR_MINUTES = 900.0
# The club's matches after which only this season says how much a player plays.
MINUTES_PRIOR_MATCHES = 5.0
# The owner-visible switch (AgentStore setting) and its default, set by the paired replay (#132).
PRIOR_SETTING = "early_season_prior"
PRIOR_DEFAULT_ON = True
SEASON_MINUTES = 38 * 90
# A price band is one £1.0m step (FPL costs are in tenths); a thin one takes in the nearest bands.
BAND_TENTHS = 10
MIN_BAND_PLAYERS = 3
MIN_BAND_MINUTES = 1  # a player counts toward a band average once they have played


@dataclass(frozen=True)
class PlayerPrior:
    points_per_90: float
    minutes_share: float  # share of the season's minutes, 0..1
    xg_per_90: float | None = None
    xa_per_90: float | None = None

    def to_doc(self) -> dict[str, float | None]:
        return {
            "points_per_90": self.points_per_90,
            "minutes_share": self.minutes_share,
            "xg_per_90": self.xg_per_90,
            "xa_per_90": self.xa_per_90,
        }

    @staticmethod
    def from_doc(doc: Mapping[str, Any]) -> PlayerPrior:
        return PlayerPrior(
            float(doc["points_per_90"]),
            float(doc["minutes_share"]),
            None if doc.get("xg_per_90") is None else float(doc["xg_per_90"]),
            None if doc.get("xa_per_90") is None else float(doc["xa_per_90"]),
        )


def prior_weight(matches_played: float) -> float:
    """Weight of the prior: 1 before any match, 0.5 at `PRIOR_STRENGTH`, falling toward 0."""
    return PRIOR_STRENGTH / (PRIOR_STRENGTH + max(0.0, matches_played))


def minutes_prior_weight(club_matches: float) -> float:
    """Weight of last season's minutes share: 1 before any match, 0 from the fifth, in a line."""
    return max(0.0, 1.0 - max(0.0, club_matches) / MINUTES_PRIOR_MATCHES)


def _float(row: Mapping[str, Any], key: str) -> float | None:
    v = row.get(key)
    return float(v) if v not in (None, "") else None


def previous_season(events: Sequence[Mapping[str, Any]]) -> str | None:
    """FPL's name for last season, such as "2025/26"; None when the events carry no dates."""
    deadline = str(events[0].get("deadline_time", "")) if events else ""
    if not deadline:
        return None
    year = int(deadline[:4])  # the first Deadline falls in the year the season starts
    return f"{year - 1}/{year % 100:02d}"


def prior_from_history_past(
    rows: Sequence[Mapping[str, Any]], *, season: str | None = None
) -> PlayerPrior | None:
    """The prior from `season` (else the latest with minutes); None when he did not play in it."""
    for row in reversed(rows):
        if season is not None and row.get("season_name") != season:
            continue
        minutes = _float(row, "minutes") or 0.0
        if minutes <= 0:
            continue
        per90 = 90.0 / minutes
        xg, xa = _float(row, "expected_goals"), _float(row, "expected_assists")
        return PlayerPrior(
            (_float(row, "total_points") or 0.0) * per90,
            min(1.0, minutes / SEASON_MINUTES),
            None if xg is None else xg * per90,
            None if xa is None else xa * per90,
        )
    return None


def band_fallback_priors(
    elements: Iterable[Mapping[str, Any]], *, finished: int, ids: Iterable[int]
) -> dict[int, PlayerPrior]:
    """Position-and-price-band averages from this season, for players with no history.

    Pooled points per 90 and mean minutes share of the players who have played. Empty before
    any Gameweek is finished: there is nothing to average.
    """
    if finished <= 0:
        return {}
    pool = [e for e in elements if (_float(e, "minutes") or 0.0) >= MIN_BAND_MINUTES]
    by_position: dict[int, list[Mapping[str, Any]]] = defaultdict(list)
    for e in pool:
        by_position[e["element_type"]].append(e)

    def band(player: Mapping[str, Any]) -> int:
        return int(player["now_cost"]) // BAND_TENTHS

    @cache
    def band_average(position: int, own: int) -> PlayerPrior | None:
        distances = sorted(abs(band(e) - own) for e in by_position[position])
        reach = distances[:MIN_BAND_PLAYERS][-1] if distances else 0
        return average([e for e in by_position[position] if abs(band(e) - own) <= reach])

    def average(group: list[Mapping[str, Any]]) -> PlayerPrior | None:
        minutes = sum(_float(e, "minutes") or 0.0 for e in group)
        if minutes <= 0:
            return None
        points = sum(_float(e, "total_points") or 0.0 for e in group)
        share = sum(min(1.0, (_float(e, "minutes") or 0.0) / (90.0 * finished)) for e in group)

        def per_90(key: str) -> float:  # FPL gives these as rates: weigh each by its minutes
            total = sum((_float(e, key) or 0.0) * (_float(e, "minutes") or 0.0) for e in group)
            return total / minutes

        return PlayerPrior(
            points * 90.0 / minutes,
            share / len(group),
            per_90("expected_goals_per_90"),
            per_90("expected_assists_per_90"),
        )

    by_id = {int(e["id"]): e for e in elements}
    out: dict[int, PlayerPrior] = {}
    for pid in ids:
        player = by_id.get(pid)
        if player is None:
            continue
        prior = band_average(player["element_type"], band(player))
        if prior is not None:
            out[pid] = prior
    return out


def _steadied(own: PlayerPrior, band: PlayerPrior) -> PlayerPrior:
    """The player's rates, with `PRIOR_MINUTES` of the band average added to his own sample."""
    minutes = own.minutes_share * SEASON_MINUTES
    weight = minutes / (minutes + PRIOR_MINUTES)

    def mix(mine: float | None, average: float | None) -> float | None:
        if mine is None or average is None:
            return mine
        return weight * mine + (1.0 - weight) * average

    return PlayerPrior(
        weight * own.points_per_90 + (1.0 - weight) * band.points_per_90,
        own.minutes_share,
        mix(own.xg_per_90, band.xg_per_90),
        mix(own.xa_per_90, band.xa_per_90),
    )


def build_priors(
    elements: Sequence[Mapping[str, Any]],
    history_past: Mapping[int, Sequence[Mapping[str, Any]]],
    *,
    finished: int,
    season: str | None = None,
) -> dict[int, PlayerPrior]:
    """Priors for the players whose history was fetched; `season` is last season's name.

    Own history steadied by the band average, else the band average alone. Before any match
    there is no average: a player then needs `PRIOR_MINUTES` of his own to have a prior.
    """
    bands = band_fallback_priors(elements, finished=finished, ids=history_past)
    out: dict[int, PlayerPrior] = {}
    for pid, rows in history_past.items():
        own, band = prior_from_history_past(rows, season=season), bands.get(pid)
        if own is None:
            if band is not None:
                out[pid] = band
        elif band is not None:
            out[pid] = _steadied(own, band)
        elif own.minutes_share * SEASON_MINUTES >= PRIOR_MINUTES:
            out[pid] = own
    return out
