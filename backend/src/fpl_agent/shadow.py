"""Bounded, local shadow log for live-only FPL signals and post-Gameweek scoring."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

MAX_RECORDS = 20_000
ODDS_FIELDS = frozenset(
    {
        "home_win",
        "draw",
        "away_win",
        "home_clean_sheet",
        "away_clean_sheet",
        *(
            f"goals_{side}_{line}"
            for side in ("over", "under")
            for line in ("0_5", "1_5", "2_5", "3_5", "4_5")
        ),
    }
)


# Explicit seam: odds stay disabled until the owner approves a provider in the PR.
class OddsSource(Protocol):
    def fetch(self, fixtures: Sequence[dict[str, Any]]) -> Mapping[int, Mapping[str, float]]: ...


class DisabledOddsSource:
    """Off-by-default provider seam; the Run never makes an odds request."""

    def fetch(self, fixtures: Sequence[dict[str, Any]]) -> Mapping[int, Mapping[str, float]]:
        return {}


def make_run_records(
    *,
    run_id: str,
    gameweek: int,
    started_at: str,
    horizon: int,
    team_ids: set[int],
    candidate_ids: set[int],
    elements: list[dict[str, Any]],
    projections: Mapping[int, Mapping[int, float]],
    fixtures: Sequence[dict[str, Any]] = (),
    fixture_odds: Mapping[int, Mapping[str, float]] | None = None,
) -> list[dict[str, Any]]:
    """Create one row per owned or shortlisted player, retaining the full Run Horizon."""
    by_id = {int(player["id"]): player for player in elements}
    selected = sorted((team_ids | candidate_ids) & by_id.keys())
    fixture_odds = fixture_odds or {}
    rows = []
    for player_id in selected:
        player = by_id[player_id]
        projection = projections.get(player_id, {})
        rows.append(
            {
                "run_id": run_id,
                "gameweek": gameweek,
                "started_at": started_at,
                "player_id": player_id,
                "projection": _finite(projection.get(gameweek)),
                "projection_by_gameweek": {
                    str(gw): _finite(projection.get(gw))
                    for gw in range(gameweek, gameweek + horizon)
                    if projection.get(gw) is not None
                },
                "signals": {
                    "ep_next": _number(player.get("ep_next")),
                    "corners_and_indirect_freekicks_order": _integer(
                        player.get("corners_and_indirect_freekicks_order")
                    ),
                    "direct_freekicks_order": _integer(player.get("direct_freekicks_order")),
                    "penalties_order": _integer(player.get("penalties_order")),
                    "odds": {
                        str(fixture_id): _safe_odds(fixture_odds[fixture_id])
                        for fixture in fixtures
                        if fixture.get("event") is not None
                        and int(fixture["event"]) in range(gameweek, gameweek + horizon)
                        and int(player.get("team", -1))
                        in (int(fixture["team_h"]), int(fixture["team_a"]))
                        and fixture.get("id") is not None
                        and (fixture_id := int(fixture["id"])) in fixture_odds
                        and _safe_odds(fixture_odds[fixture_id])
                    },
                },
            }
        )
    return rows


class ShadowLog:
    """JSONL signal log capped at 20,000 player rows (latest rows retained)."""

    def __init__(self, data_dir: Path, *, max_records: int = MAX_RECORDS) -> None:
        if max_records < 1:
            raise ValueError("max_records must be positive")
        self.path = Path(data_dir) / "shadow-signals.jsonl"
        self.max_records = max_records
        self._lock = threading.Lock()

    def read(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self.path.open() as source:
            return [json.loads(line) for line in source if line.strip()]

    def append(self, records: Iterable[dict[str, Any]]) -> None:
        incoming = list(records)
        if not incoming:
            return
        with self._lock:
            existing = self.read()
            run_ids = {row["run_id"] for row in incoming}
            # Resume/retry of one graph node replaces the same Run's prior rows.
            retained = [row for row in existing if row.get("run_id") not in run_ids]
            rows = (retained + incoming)[-self.max_records :]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(f".{self.path.name}.{os.getpid()}.tmp")
            content = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
            temporary.write_text(content)
            os.replace(temporary, self.path)


def build_report(
    records: Iterable[dict[str, Any]], *, gameweek: int, actual_points: Mapping[int, int]
) -> dict[str, Any]:
    rows = [
        row
        for row in records
        if row.get("gameweek") == gameweek and int(row.get("player_id", -1)) in actual_points
    ]
    forecasts: dict[str, Any] = {}
    ep_rows = [row for row in rows if _number(row.get("signals", {}).get("ep_next")) is not None]
    for key, subset in (
        ("ep_next", ep_rows),
        ("projection", ep_rows),  # paired baseline: same players with an ep_next value
    ):
        errors = [
            float(actual_points[int(row["player_id"])])
            - float(row["signals"]["ep_next"] if key == "ep_next" else row.get("projection") or 0.0)
            for row in subset
        ]
        forecasts[key] = {
            "players": len(subset),
            "mae": _mean(abs(error) for error in errors),
            "bias": _mean(errors),
        }
    set_pieces: dict[str, Any] = {}
    for signal in (
        "corners_and_indirect_freekicks_order",
        "direct_freekicks_order",
        "penalties_order",
    ):
        eligible = [row for row in rows if row.get("projection") is not None]
        covered = [
            row for row in eligible if _integer(row.get("signals", {}).get(signal)) is not None
        ]
        groups: dict[str, list[float]] = {"on_duty": [], "off_duty": []}
        for row in eligible:
            player_order = _integer(row.get("signals", {}).get(signal))
            group = "on_duty" if player_order == 1 else "off_duty"
            groups[group].append(actual_points[int(row["player_id"])] - float(row["projection"]))
        set_pieces[signal] = {
            "coverage": {
                "players": len(covered),
                "eligible": len(eligible),
                "rate": len(covered) / len(eligible) if eligible else None,
            },
            "on_duty": _residual_summary(groups["on_duty"]),
            "off_duty": _residual_summary(groups["off_duty"]),
            "duty_definition": (
                "on duty means FPL order 1; all other values, including missing, are off duty"
            ),
        }
    return {
        "gameweek": gameweek,
        "players": len(rows),
        "points_forecasts": forecasts,
        "set_pieces": set_pieces,
    }


def render_report(report: dict[str, Any]) -> str:
    lines = [
        f"# Shadow signal report: Gameweek {report['gameweek']}",
        "",
        f"Players with actual points: {report['players']}",
        "",
        "## Points forecast error",
        "",
        "| Signal | Players | MAE | Bias (actual − forecast) |",
        "|---|---:|---:|---:|",
    ]
    for key, stats in report["points_forecasts"].items():
        lines.append(
            f"| {key} | {stats['players']} | {_fmt(stats['mae'])} | {_fmt(stats['bias'])} |"
        )
    lines.extend(
        [
            "",
            "## Set-piece coverage and projection residual",
            "",
            "Positive residual means actual points exceeded the projection. "
            "On duty means FPL order 1.",
            "",
            "| Signal | Coverage | On-duty mean residual (n) | Off-duty mean residual (n) |",
            "|---|---:|---:|---:|",
        ]
    )
    for key, stats in report["set_pieces"].items():
        coverage = stats["coverage"]
        lines.append(
            f"| {key} | {coverage['players']}/{coverage['eligible']} "
            f"({_fmt(coverage['rate'])}) | "
            f"{_fmt(stats['on_duty']['mean_residual'])} "
            f"({stats['on_duty']['players']}) | "
            f"{_fmt(stats['off_duty']['mean_residual'])} "
            f"({stats['off_duty']['players']}) |"
        )
    lines.extend(
        [
            "",
            "Odds are omitted until the owner confirms a provider. These are descriptive "
            "shadow measurements, not causal estimates.",
            "",
        ]
    )
    return "\n".join(lines)


def _safe_odds(markets: Mapping[str, float]) -> dict[str, float]:
    """Keep only normalized numeric market fields; never persist provider metadata or keys."""
    return {
        key: number
        for key, value in markets.items()
        if key in ODDS_FIELDS and (number := _number(value)) is not None
    }


def _residual_summary(values: list[float]) -> dict[str, Any]:
    return {
        "players": len(values),
        "mean_residual": _mean(values),
        "mae": _mean(abs(value) for value in values),
    }


def _mean(values: Iterable[float]) -> float | None:
    values = list(values)
    return round(sum(values) / len(values), 3) if values else None


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _finite(value: Any) -> float | None:
    return _number(value)


def _integer(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"
