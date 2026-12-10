"""Do Lessons make Projections more accurate? A point-in-time replay over finished Gameweeks.

For each Gameweek the Lessons are derived from earlier Gameweeks only, applied to that Gameweek's
replayed Projections and compared with the final points. No LLM is involved.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from statistics import mean, stdev
from typing import Any
from unittest.mock import patch

from fpl_agent.fpl_client import FplClient
from fpl_agent.plan import project
from fpl_agent.retro_lesson_history import LessonHistory, gameweek_evidence, replay_snapshot
from fpl_agent.rules import is_final
from fpl_agent.workflow import lessons as rule
from fpl_agent.workflow.lessons import LessonEvidence, derive_lessons

History = dict[int, list[LessonEvidence]]
Factors = dict[tuple[int, int], float]  # (club, position) to the relative change
Rule = Callable[[History, int], Factors]

FIRST_GAMEWEEK = 6  # the first with a full five-Gameweek evidence window behind it


@dataclass(frozen=True)
class Replay:
    evidence: History
    # Per Gameweek: club, position, projected and actual points of every player projected above 0.
    players: dict[int, list[tuple[int, int, float, int]]]


def replay(client: FplClient, cache: Path) -> Replay:
    bootstrap = client.get("/bootstrap-static/").body
    final = [int(event["id"]) for event in bootstrap["events"] if is_final(event)]
    if not final:
        raise ValueError("no Gameweek has final results yet")
    # Player histories grow every Gameweek, so each one has its own cache.
    raw = LessonHistory(cache, client).replay_input(bootstrap, cache / f"gw{final[-1]}")
    clubs = {int(team["id"]): team["name"] for team in bootstrap["teams"]}
    evidence: History = {}
    players = {}
    for gw in final:
        live = client.get(f"/event/{gw}/live/").body
        snapshot = replay_snapshot(gw, raw)
        points = {
            pid: projection.by_gameweek[gw]
            for pid, projection in project(snapshot, horizon=1, minutes_from_starts=True).items()
        }
        evidence[gw] = gameweek_evidence(snapshot, live, clubs, points)
        actual = {int(row["id"]): int(row["stats"]["total_points"]) for row in live["elements"]}
        players[gw] = [
            (int(p["team"]), int(p["element_type"]), points[p["id"]], actual.get(p["id"], 0))
            for p in snapshot.bootstrap["elements"]
            if points[p["id"]] > 0
        ]
    return Replay(evidence, players)


def current_rule(history: History, gameweek: int) -> Factors:
    return {
        (lesson.team, position): lesson.factor
        for lesson in derive_lessons(history)
        if lesson.applies(gameweek)
        for position in lesson.positions
    }


def first_rule(history: History, gameweek: int) -> Factors:
    """The rule of 9 December 2026: 3 of 5 Gameweeks, supporting ones only, never withdrawn."""
    found: dict[tuple[int, int], tuple[float, int]] = {}
    for gw in sorted(history):
        for row in history[gw]:
            window = [
                r
                for week in range(gw - 4, gw + 1)
                for r in history.get(week, [])
                if (r.team, r.position) == (row.team, row.position) and r.direction == row.direction
            ]
            projected = sum(r.projected for r in window)
            if row.direction and len(window) >= 3 and projected > 0:
                change = (sum(r.actual for r in window) - projected) / projected
                found[row.team, row.position] = max(-0.15, min(0.15, change)), gw + 6
    return {key: change for key, (change, expires) in found.items() if gameweek <= expires}


def only(rule_: Rule, sign: int) -> Rule:
    return lambda history, gw: {k: f for k, f in rule_(history, gw).items() if f * sign > 0}


def cut_everyone(history: History, _: int) -> Factors:
    """A control that knows nothing about clubs: the same cut for every player."""
    return {(row.team, row.position): -0.08 for rows in history.values() for row in rows}


def score(data: Replay, rule_: Rule) -> dict[str, Any]:
    """Errors with the rule against none, for the players it changes and for everyone."""
    changed: list[tuple[float, float, int]] = []
    everyone: list[tuple[float, float, int]] = []
    by_gameweek = []
    groups = 0
    weeks = [gw for gw in sorted(data.players) if gw >= FIRST_GAMEWEEK]
    for gw in weeks:
        factors = rule_({w: rows for w, rows in data.evidence.items() if w < gw}, gw)
        groups += len(factors)
        week = []
        for team, position, projected, actual in data.players[gw]:
            row = (projected, projected * (1 + factors.get((team, position), 0.0)), actual)
            week.append(row)
            if (team, position) in factors:
                changed.append(row)
        everyone += week
        by_gameweek.append(sum((new - a) ** 2 - (old - a) ** 2 for old, new, a in week))
    spread = stdev(by_gameweek) / sqrt(len(weeks)) if len(weeks) > 1 else 0.0
    return {
        "gameweeks": len(weeks),
        "groups_per_gameweek": round(groups / max(1, len(weeks)), 1),
        "affected": _errors(changed),
        "overall": _errors(everyone),
        "worse_gameweeks": sum(change > 0 for change in by_gameweek),
        "t": round(mean(by_gameweek) / spread, 2) if spread else None,
    }


def _errors(rows: list[tuple[float, float, int]]) -> dict[str, float | int]:
    if not rows:
        return {"n": 0}
    return {
        "n": len(rows),
        "rmse_none": round(sqrt(mean((old - a) ** 2 for old, _, a in rows)), 3),
        "rmse": round(sqrt(mean((new - a) ** 2 for _, new, a in rows)), 3),
        "mae_none": round(mean(abs(old - a) for old, _, a in rows), 3),
        "mae": round(mean(abs(new - a) for _, new, a in rows), 3),
    }


def report(data: Replay) -> str:
    """Markdown: the rules compared, then how far the thresholds matter."""
    settings: list[tuple[str, dict[str, float]]] = [
        (f"{weeks} of 5 Gameweeks", {"MIN_SUPPORTING_GWS": weeks}) for weeks in (3, 4, 5)
    ]
    settings += [(f"shrink by {n} points", {"SHRINK_POINTS": n}) for n in (0, 25, 100)]
    settings += [(f"at least {x:.0%} effect", {"MIN_EFFECT": x}) for x in (0.0, 0.1)]
    settings += [(f"at most {n} Lessons", {"MAX_LESSONS": n}) for n in (4, 12)]
    rules: list[tuple[str, Rule, dict[str, float]]] = [
        ("First rule", first_rule, {}),
        ("First rule, Favour only", only(first_rule, 1), {}),
        ("First rule, Avoid only", only(first_rule, -1), {}),
        ("**Current rule**", current_rule, {}),
        ("Current rule, Favour only", only(current_rule, 1), {}),
        ("Current rule, Avoid only", only(current_rule, -1), {}),
        ("Control: 8% off everyone", cut_everyone, {}),
        *((name, current_rule, changes) for name, changes in settings),
    ]
    header = (
        "| Rule | Groups per GW | Affected players | RMSE none → rule | MAE none → rule "
        "| Overall RMSE | Worse GWs | t |"
    )
    lines = [header, "|---|---:|---:|---|---|---|---:|---:|"]
    for name, rule_, changes in rules:
        with patch.multiple(rule, **changes) if changes else nullcontext():
            row = score(data, rule_)
        a, o = row["affected"], row["overall"]
        if not a["n"]:
            lines.append(f"| {name} | 0 | 0 | — | — | — | — | — |")
            continue
        lines.append(
            f"| {name} | {row['groups_per_gameweek']} | {a['n']} of {o['n']} "
            f"| {_change(a, 'rmse')} | {_change(a, 'mae')} | {_change(o, 'rmse')} "
            f"| {row['worse_gameweeks']} of {row['gameweeks']} | {row['t']} |"
        )
    return "\n".join(lines)


def _change(errors: dict[str, float | int], metric: str) -> str:
    none, with_rule = errors[f"{metric}_none"], errors[metric]
    return f"{none:.3f} → {with_rule:.3f} ({with_rule / none - 1:+.1%})"
