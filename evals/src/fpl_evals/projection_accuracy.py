"""Are Projections too high or too low, and which part of them? A point-in-time replay.

Every finished Gameweek's Projections are rebuilt from what was known before its Deadline and
compared with the final points, with the owner's settings and no LLM. "Before" restores the
fault found in December 2026, when minutes from starts counted appearance points twice.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from statistics import fmean, stdev
from typing import Any
from unittest.mock import patch

from fpl_agent.fpl_client import FplClient
from fpl_agent.plan import project, projections
from fpl_agent.retro_lesson_history import LessonHistory, replay_snapshot
from fpl_agent.rules import is_final
from fpl_agent.snapshot import Snapshot, SnapshotStore
from fpl_agent.workflow.store import AgentStore

FIRST_GAMEWEEK = 6  # as in the Lessons replay, so the two can be compared
POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
_NO_POINTS = dict.fromkeys(POSITIONS, 0.0)
# Each term alone, at full weight, so it can be read against the points it stands for.
_TERMS: dict[str, dict[str, Any]] = {
    "Form": {"W_FORM": 1.0, "W_PPG": 0.0, "W_MODEL": 0.0},
    "Points per game": {"W_FORM": 0.0, "W_PPG": 1.0, "W_MODEL": 0.0},
    "Appearance": {"GOAL_POINTS": _NO_POINTS, "ASSIST_POINTS": 0, "CLEAN_SHEET_POINTS": _NO_POINTS},
    "Goals and assists": {"CLEAN_SHEET_POINTS": _NO_POINTS},  # less the appearance term
    "Clean sheets": {"GOAL_POINTS": _NO_POINTS, "ASSIST_POINTS": 0},  # less the appearance term
}
_MODEL_ONLY = {"W_FORM": 0.0, "W_PPG": 0.0, "W_MODEL": 1.0}


@dataclass(frozen=True)
class Row:
    gameweek: int
    player: dict[str, Any]
    fixtures: tuple[tuple[bool, int], ...]  # at home, difficulty
    before: float
    after: float
    terms_before: dict[str, float]
    terms: dict[str, float]
    expected_minutes: float
    minutes: int
    points: int
    scored: dict[str, int]  # FPL's own reason to points


Value = Callable[[Row], float]


def appearance_paid_twice() -> AbstractContextManager[Any]:
    """Restore the fault: 4 points for 60 minutes and 2 for fewer, with minutes from starts."""
    correct = projections._per_match_components

    def faulty(player: Any, finished: int, *args: Any, **kwargs: Any) -> tuple[float, float]:
        rest, clean_sheet = correct(player, finished, *args, **kwargs)
        profile = kwargs.get("minutes_profile")
        if kwargs["minutes_from_starts"] and finished >= 2 and profile:
            rest += projections.W_MODEL * sum(
                profile.get(f"{kind}_rate", 0.0) * (1 + profile.get(f"{kind}_60_rate", 0.0))
                for kind in ("start", "sub")
            )
        return rest, clean_sheet

    return patch.object(projections, "_per_match_components", faulty)


def rows_for(
    snapshot: Snapshot, live: dict[str, Any], *, club_strength: bool, prior: bool = False
) -> list[Row]:
    """Every player projected above 0, with the Projection, its terms and the final result."""
    gw = snapshot.gameweek

    def points(**constants: Any) -> dict[int, float]:
        with patch.multiple(projections, **constants) if constants else nullcontext():
            projected = project(
                snapshot,
                horizon=1,
                use_prior=prior,
                minutes_from_starts=True,
                team_strength=club_strength,
            )
        return {pid: projection.by_gameweek[gw] for pid, projection in projected.items()}

    def terms() -> dict[str, dict[int, float]]:
        found = {
            name: points(**(constants if "W_MODEL" in constants else _MODEL_ONLY | constants))
            for name, constants in _TERMS.items()
        }
        for name in ("Goals and assists", "Clean sheets"):
            found[name] = {pid: v - found["Appearance"][pid] for pid, v in found[name].items()}
        return found

    after, terms_after = points(), terms()
    with appearance_paid_twice():
        before, terms_before = points(), terms()
    results = {int(row["id"]): row for row in live["elements"]}
    fixtures = projections._fixtures_by_team(snapshot.fixtures, {gw})
    profiles = projections._minutes_profiles_from_snapshot(snapshot)
    finished = sum(bool(event.get("finished")) for event in snapshot.bootstrap["events"])
    rows = []
    for player in snapshot.bootstrap["elements"]:
        pid = player["id"]
        if after[pid] <= 0:
            continue
        own = tuple(
            (home, difficulty) for home, difficulty, _ in fixtures.get((player["team"], gw), [])
        )
        profile = player.get("recent_minutes_profile") or profiles.get(pid)
        minutes = (
            sum(profile[f"{kind}_rate"] * profile[f"{kind}_minutes"] for kind in ("start", "sub"))
            if profile
            else min(90.0, float(player["minutes"]) / max(1, finished))
        )
        result = results.get(pid, {"stats": {}})
        scored: Counter[str] = Counter()
        for match in result.get("explain", []):
            for reason in match["stats"]:
                scored[reason["identifier"]] += int(reason["points"])
        rows.append(
            Row(
                gw,
                player,
                own,
                before[pid],
                after[pid],
                {name: values[pid] for name, values in terms_before.items()},
                {name: values[pid] for name, values in terms_after.items()},
                minutes * len(own) * projections._availability(player, first=True),
                int(result["stats"].get("minutes", 0)),
                int(result["stats"].get("total_points", 0)),
                dict(scored),
            )
        )
    return rows


def replay(
    client: FplClient,
    cache: Path,
    *,
    club_strength: bool,
    prior: bool = False,
    gameweeks: Iterable[int] | None = None,
) -> list[Row]:
    bootstrap = client.get("/bootstrap-static/").body
    final = [int(event["id"]) for event in bootstrap["events"] if is_final(event)]
    wanted = set(gameweeks or [gw for gw in final if gw >= FIRST_GAMEWEEK])
    chosen = [gw for gw in final if gw in wanted]
    if not chosen:
        raise ValueError("none of these Gameweeks has final results yet")
    raw = LessonHistory(cache, client).replay_input(bootstrap, cache / f"gw{final[-1]}")
    return [
        row
        for gw in chosen
        for row in rows_for(
            replay_snapshot(gw, raw),
            client.get(f"/event/{gw}/live/").body,
            club_strength=club_strength,
            prior=prior,
        )
    ]


def saved_live(
    client: FplClient, data_dir: Path, *, club_strength: bool
) -> Iterator[tuple[int, list[Row], dict[int, float]]]:
    """Final Gameweeks with a saved Snapshot: FPL's own status, and the Run's own Projections."""
    store, runs = SnapshotStore(data_dir), AgentStore(data_dir / "agent.db")
    for event in client.get("/bootstrap-static/").body["events"]:
        gw = int(event["id"])
        if not is_final(event) or not (paths := store.paths(gw)):
            continue
        snapshot = store.load(paths[-1])
        for earlier in range(max(1, gw - 5), gw):  # older Snapshots did not keep these
            path = f"/event/{earlier}/live/"
            snapshot.responses.setdefault(path, client.get(path))
        live = client.get(f"/event/{gw}/live/").body
        rows = rows_for(snapshot, live, club_strength=club_strength)
        yield gw, rows, runs.projections_for_lesson(gw)


def errors(rows: Sequence[Row], value: Value) -> dict[str, float]:
    gaps = [value(row) - row.points for row in rows]
    return {
        "n": len(rows),
        "projected": fmean(value(row) for row in rows),
        "actual": fmean(row.points for row in rows),
        "bias": fmean(gaps),
        "rmse": sqrt(fmean(gap**2 for gap in gaps)),
        "mae": fmean(map(abs, gaps)),
    }


def before(row: Row) -> float:
    return row.before


def after(row: Row) -> float:
    return row.after


def cut(value: Value, share: float) -> Value:
    return lambda row: value(row) * (1 - share)


def best_cut(rows: Sequence[Row], value: Value) -> float:
    """The flat cut with the lowest squared error on these rows; none without any rows."""
    if not rows:
        return 0.0
    return 1 - sum(value(r) * r.points for r in rows) / sum(value(r) ** 2 for r in rows)


def held_out_cut(rows: Sequence[Row], value: Value) -> tuple[Value, list[float]]:
    """A flat cut chosen for each Gameweek from the other ones, and the cuts chosen."""
    cuts = {
        gw: best_cut([r for r in rows if r.gameweek != gw], value)
        for gw in sorted({r.gameweek for r in rows})
    }
    return (lambda row: value(row) * (1 - cuts[row.gameweek])), list(cuts.values())


def unbiased_payment(rows: Sequence[Row]) -> float:
    """How many times FPL's appearance points the term must pay for these rows to have no bias."""
    paid = projections.W_MODEL * sum(r.terms["Appearance"] for r in rows)
    return 1 - sum(r.after - r.points for r in rows) / paid


_BANDS = ((0, "under 2"), (2, "2 to 3"), (3, "3 to 4"), (4, "4 to 5"), (5, "5 or more"))
_GROUPS: dict[str, Callable[[Row], str]] = {
    "Position": lambda r: f"{r.player['element_type']} {POSITIONS[r.player['element_type']]}",
    # By the "before" value, so both columns describe the same players.
    "Projected points": lambda r: next(
        f"{low} {name}" for low, name in reversed(_BANDS) if r.before >= low
    ),
    "Price": lambda r: (
        "1 under £5.0m"
        if r.player["now_cost"] < 50
        else "2 £5.0m to £7.4m"
        if r.player["now_cost"] < 75
        else "3 £7.5m or more"
    ),
    "Expected minutes": lambda r: (
        "1 under 30"
        if r.expected_minutes < 30
        else "2 30 to 59"
        if r.expected_minutes < 60
        else "3 60 to 79"
        if r.expected_minutes < 80
        else "4 80 or more"
    ),
    "Venue": lambda r: "1 Home" if r.fixtures[0][0] else "2 Away",
    "Fixture difficulty": lambda r: f"{r.fixtures[0][1]} rated {r.fixtures[0][1]}",
}


def _percent(error: dict[str, float]) -> str:
    return f"{error['projected'] / error['actual'] - 1:+.1%}" if error["actual"] else "—"


def accuracy_table(rows: Sequence[Row], values: dict[str, Value]) -> list[str]:
    groups: list[tuple[str, list[Row]]] = [
        ("All", list(rows)),
        ("Played", [r for r in rows if r.minutes > 0]),
        ("Played 60+", [r for r in rows if r.minutes >= 60]),
        *(
            (name, [r for r in rows if r.player["element_type"] == position])
            for position, name in POSITIONS.items()
        ),
    ]
    lines = [
        "| Players | Projection | N | Projected | Actual | Bias | Bias % | RMSE | MAE |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, members in groups:
        for label, value in values.items() if members else ():
            e = errors(members, value)
            lines.append(
                f"| {name} | {label} | {e['n']} | {e['projected']:.2f} | {e['actual']:.2f} "
                f"| {e['bias']:+.2f} | {_percent(e)} | {e['rmse']:.3f} | {e['mae']:.3f} |"
            )
    return lines


def breakdown_table(rows: Sequence[Row]) -> list[str]:
    lines = [
        "| Split | Group | N | Actual | Bias before | Bias after | RMSE before → after |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for split, key in _GROUPS.items():
        for group in sorted({key(r) for r in rows}):
            members = [r for r in rows if key(r) == group]
            old, new = errors(members, before), errors(members, after)
            lines.append(
                f"| {split} | {group.split(' ', 1)[1]} | {old['n']} | {old['actual']:.2f} "
                f"| {old['bias']:+.2f} ({_percent(old)}) | {new['bias']:+.2f} ({_percent(new)}) "
                f"| {old['rmse']:.3f} → {new['rmse']:.3f} |"
            )
    return lines


def terms_table(rows: Sequence[Row]) -> list[str]:
    def scored(*reasons: str) -> float:
        return fmean(sum(row.scored.get(reason, 0) for reason in reasons) for row in rows)

    total = fmean(row.points for row in rows)
    known = {
        "Appearance": scored("minutes"),
        "Goals and assists": scored("goals_scored", "assists"),
        "Clean sheets": scored("clean_sheets"),
    }
    weights = {"Form": projections.W_FORM, "Points per game": projections.W_PPG}
    lines = [
        "| Term, at full weight | Weight | Actual | Before | After |",
        "|---|---:|---:|---:|---:|",
    ]
    for name in _TERMS:
        lines.append(
            f"| {name} | {weights.get(name, projections.W_MODEL)} | {known.get(name, total):.2f} "
            f"| {fmean(r.terms_before[name] for r in rows):.2f} "
            f"| {fmean(r.terms[name] for r in rows):.2f} |"
        )
    bonus = scored("bonus")
    other = total - sum(known.values()) - bonus
    lines.append(f"| Bonus (no term) | — | {bonus:.2f} | — | — |")
    lines.append(f"| Saves, defending, cards, goals conceded (no term) | — | {other:.2f} | — | — |")
    return lines


def gameweeks_table(rows: Sequence[Row]) -> tuple[list[str], str]:
    lines = [
        "| GW | N | Bias before | Bias after | RMSE before → after |",
        "|---:|---:|---:|---:|---|",
    ]
    changes = []
    for gw in sorted({r.gameweek for r in rows}):
        members = [r for r in rows if r.gameweek == gw]
        old, new = errors(members, before), errors(members, after)
        changes.append(new["rmse"] ** 2 - old["rmse"] ** 2)
        lines.append(
            f"| {gw} | {old['n']} | {_percent(old)} | {_percent(new)} "
            f"| {old['rmse']:.3f} → {new['rmse']:.3f} |"
        )
    better = f"Squared error is lower in {sum(c < 0 for c in changes)} of {len(changes)} Gameweeks"
    if len(changes) > 1 and (spread := stdev(changes)):
        better += f" (t {fmean(changes) / (spread / sqrt(len(changes))):.1f})"
    return lines, better + "."


def report(rows: Sequence[Row]) -> str:
    minutes = sum(r.expected_minutes for r in rows) / sum(r.minutes for r in rows)
    ratios = {
        name: sum(map(value, rows)) / sum(r.points for r in rows)
        for name, value in (("before", before), ("after", after))
    }
    minutes_line = (
        f"Expected minutes are {minutes - 1:+.1%} against actual minutes. Projected points per "
        f"expected minute are {ratios['before'] / minutes - 1:+.1%} before and "
        f"{ratios['after'] / minutes - 1:+.1%} after, against actual points per minute."
    )
    weeks, better = gameweeks_table(rows)
    payments = [
        unbiased_payment(others)
        for gw in sorted({r.gameweek for r in rows})
        if (others := [r for r in rows if r.gameweek != gw])
    ]
    if payments:
        better += (
            " Fitted with one Gameweek left out at a time, the appearance term has no bias at "
            f"{min(payments):.2f} to {max(payments):.2f} times FPL's points (before: 2, after: 1)."
        )
    cut_before, cuts_before = held_out_cut(rows, before)
    cut_after, cuts_after = held_out_cut(rows, after)
    values = {
        "Before": before,
        "Before, less 8%": cut(before, 0.08),
        f"Before, held-out cut ({min(cuts_before):.0%} to {max(cuts_before):.0%})": cut_before,
        "**After**": after,
        f"After, held-out cut ({min(cuts_after):.0%} to {max(cuts_after):.0%})": cut_after,
    }
    return "\n".join(
        [
            "### Accuracy",
            "",
            *accuracy_table(rows, values),
            "",
            minutes_line,
            "",
            "### By Gameweek",
            "",
            *weeks,
            "",
            better,
            "",
            "### Where the bias is",
            "",
            *breakdown_table(rows),
            "",
            "### By term",
            "",
            *terms_table(rows),
        ]
    )


def live_report(gameweek: int, rows: Sequence[Row], saved: dict[int, float]) -> str:
    lines = [f"### Saved Snapshot of GW{gameweek}", ""]
    lines += accuracy_table(rows, {"Before": before, "**After**": after})
    if run := [r for r in rows if saved.get(r.player["id"], 0) > 0]:
        e = errors(run, lambda r: saved[r.player["id"]])
        lines.append(
            f"\nThe newest saved Run projected {e['projected']:.2f} for {e['n']} of these players, "
            f"who scored {e['actual']:.2f} ({_percent(e)}, RMSE {e['rmse']:.3f})."
        )
    return "\n".join(lines)
