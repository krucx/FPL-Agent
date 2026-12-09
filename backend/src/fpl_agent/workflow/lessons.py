"""Club and position Lessons and their bounded effect on Projections."""

from __future__ import annotations

from dataclasses import dataclass, replace

from fpl_agent.plan import Projection
from fpl_agent.snapshot import Snapshot

MAX_ADJUSTMENT = 0.15
MIN_EVIDENCE_GWS = 3
EVIDENCE_WINDOW = 5
LIFETIME_GWS = 6
POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
ATTACK_POSITIONS = {3, 4}


@dataclass(frozen=True)
class Lesson:
    id: str
    team: int
    position: int
    factor: float
    evidence_gws: int
    expires_gw: int  # last Gameweek the Lesson applies to
    enabled: bool = True
    note: str = ""

    def applies(self, gameweek: int) -> bool:
        return (
            self.enabled and self.evidence_gws >= MIN_EVIDENCE_GWS and gameweek <= self.expires_gw
        )


@dataclass(frozen=True)
class LessonEvidence:
    team: int
    club: str
    position: int
    projected: float
    actual: int
    underlying_delta: float | None

    @property
    def direction(self) -> int:
        # FPL rounds the expected stats. Treat a floating-point tie as neutral.
        if self.underlying_delta is not None:
            if self.actual > self.projected and self.underlying_delta > 1e-9:
                return 1
            if self.actual < self.projected and self.underlying_delta < -1e-9:
                return -1
        return 0


def _cap(change: float) -> float:
    return max(-MAX_ADJUSTMENT, min(MAX_ADJUSTMENT, change))


def derive_lessons(history: dict[int, list[LessonEvidence]]) -> list[Lesson]:
    """Replay the rolling window and renew only on new, corroborating evidence."""
    lessons: dict[tuple[int, int], Lesson] = {}
    indexed = {gw: {(row.team, row.position): row for row in rows} for gw, rows in history.items()}
    for gw, groups in sorted(indexed.items()):
        window = [indexed.get(week, {}) for week in range(max(1, gw - EVIDENCE_WINDOW + 1), gw + 1)]
        for key, group in groups.items():
            direction = group.direction
            if direction == 0:
                continue
            matching = [
                row
                for week in window
                if (row := week.get(key)) is not None and row.direction == direction
            ]
            count = len(matching)
            if count < MIN_EVIDENCE_GWS:
                continue
            expected = sum(row.projected for row in matching)
            if expected <= 0:
                continue
            change = _cap((sum(row.actual for row in matching) - expected) / expected)
            comparison = "above" if direction > 0 else "below"
            underlying = (
                "xG + xA" if group.position in ATTACK_POSITIONS else "goals conceded against xGC"
            )
            note = (
                f"{group.club} {POSITIONS[group.position]} {change:+.0%}: {comparison} projection "
                f"in {count} of the last {EVIDENCE_WINDOW} Gameweeks, {underlying} agrees"
            )
            lessons[key] = Lesson(
                f"retro-club-position-{group.team}-{group.position}",
                *key,
                change,
                count,
                gw + LIFETIME_GWS,
                note=note,
            )
    return [lessons[key] for key in sorted(lessons)]


def lesson_effects(lessons: list[Lesson], snap: Snapshot) -> dict[int, tuple[float, list[Lesson]]]:
    """Each affected player's Projection multiplier and the active Lessons behind it."""
    active: dict[tuple[int, int], list[Lesson]] = {}
    for lesson in lessons:
        if lesson.applies(snap.gameweek):
            active.setdefault((lesson.team, lesson.position), []).append(lesson)
    if not active:
        return {}
    effects = {}
    for player in snap.bootstrap["elements"]:
        matching = active.get((player["team"], player["element_type"]))
        if matching:
            multiplier = 1.0 + _cap(sum(_cap(lesson.factor) for lesson in matching))
            effects[player["id"]] = (multiplier, matching)
    return effects


def apply_lessons(
    projections: dict[int, Projection], lessons: list[Lesson], snap: Snapshot
) -> tuple[dict[int, Projection], list[str]]:
    """Adjusted Projections and the ids of the Lessons that applied."""
    effects = lesson_effects(lessons, snap)
    if not effects:
        return projections, []
    adjusted = dict(projections)
    used: set[str] = set()
    for player_id, (multiplier, matching) in effects.items():
        projection = projections.get(player_id)
        if projection is not None:
            adjusted[player_id] = replace(
                projection,
                by_gameweek={
                    gw: points * multiplier for gw, points in projection.by_gameweek.items()
                },
            )
            used.update(lesson.id for lesson in matching)
    return adjusted, sorted(used)
