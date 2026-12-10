"""Club and position Lessons and their bounded effect on Projections."""

from __future__ import annotations

from dataclasses import dataclass, replace

from fpl_agent.plan import Projection
from fpl_agent.snapshot import Snapshot

MAX_ADJUSTMENT = 0.15
EVIDENCE_WINDOW = 5
MIN_EVIDENCE_GWS = 3  # for a club and position trend in the Retrospective
# The bar for a Lesson. Chosen from the replay in docs/evals/lessons-gw6-14.md.
MIN_SUPPORTING_GWS = 4
SHRINK_POINTS = 50.0  # projected points of "no effect" added to each group's evidence
MIN_EFFECT = 0.05
MAX_LESSONS = 8
LIFETIME_GWS = 6  # the set normally changes every Gameweek; this bounds a set nobody rebuilt
POSITIONS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
ATTACK_POSITIONS = {3, 4}
UNITS: tuple[tuple[int, ...], ...] = ((1, 2), (3, 4))  # a club's defence and its attack


@dataclass(frozen=True)
class Lesson:
    id: str
    team: int
    club: str
    positions: list[int]
    factor: float
    evidence_gws: int  # supporting Gameweeks within the window
    projected: float  # the group's points over the window
    actual: int
    expires_gw: int  # last Gameweek the Lesson applies to
    enabled: bool = True  # False when the owner ignores it
    note: str = ""

    @property
    def direction(self) -> int:
        return 1 if self.factor > 0 else -1

    def applies(self, gameweek: int) -> bool:
        return self.enabled and gameweek <= self.expires_gw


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
    """The whole active set after the newest Gameweek in `history`, strongest first.

    It is rebuilt from the evidence alone, so a later Gameweek replaces it and any earlier set
    can be reproduced.
    """
    if not history:
        return []
    latest = max(history)
    groups: dict[tuple[int, int], list[LessonEvidence]] = {}
    for gw in range(latest - EVIDENCE_WINDOW + 1, latest + 1):
        for row in history.get(gw, []):
            groups.setdefault((row.team, row.position), []).append(row)

    found: dict[tuple[int, tuple[int, ...], int], list[list[LessonEvidence]]] = {}
    for (team, position), rows in sorted(groups.items()):
        direction = 1 if sum(row.actual - row.projected for row in rows) > 0 else -1
        if sum(row.direction == direction for row in rows) >= MIN_SUPPORTING_GWS:
            unit = next(pair for pair in UNITS if position in pair)
            found.setdefault((team, unit, direction), []).append(rows)

    ranked = []
    for (team, unit, direction), merged in found.items():
        rows = [row for group in merged for row in group]
        projected, actual = sum(row.projected for row in rows), sum(row.actual for row in rows)
        effect = (actual - projected) / (projected + SHRINK_POINTS)
        if abs(effect) < MIN_EFFECT:
            continue
        positions = [group[0].position for group in merged]
        count = min(sum(row.direction == direction for row in group) for group in merged)
        factor = _cap(effect)
        club = rows[-1].club
        names = " and ".join(POSITIONS[position] for position in positions)
        comparison = "above" if direction > 0 else "below"
        underlying = "xG + xA" if unit[0] in ATTACK_POSITIONS else "goals conceded against xGC"
        lesson = Lesson(
            id=f"lesson-{team}-{'-'.join(map(str, positions))}-{comparison}",
            team=team,
            club=club,
            positions=positions,
            factor=factor,
            evidence_gws=count,
            projected=round(projected, 1),
            actual=actual,
            expires_gw=latest + LIFETIME_GWS,
            note=(
                f"{club} {names} {factor:+.0%}: {comparison} projection in {count} of the last "
                f"{EVIDENCE_WINDOW} Gameweeks, {underlying} agrees"
            ),
        )
        ranked.append((abs(effect), lesson))
    ranked.sort(key=lambda item: (-item[0], item[1].id))
    return [lesson for _, lesson in ranked[:MAX_LESSONS]]


def lesson_effects(lessons: list[Lesson], snap: Snapshot) -> dict[int, tuple[float, list[Lesson]]]:
    """Each affected player's Projection multiplier and the active Lessons behind it."""
    active: dict[tuple[int, int], list[Lesson]] = {}
    for lesson in lessons:
        if lesson.applies(snap.gameweek):
            for position in lesson.positions:
                active.setdefault((lesson.team, position), []).append(lesson)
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
