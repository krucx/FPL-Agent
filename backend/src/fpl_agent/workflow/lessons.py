"""Lessons: bounded, expiring adjustments to Projections, computed by code from Retrospective
data (the Retrospective ticket writes them; until then the store holds none).

A Lesson scales the Projections of one player, one club or one position. It only applies if it
is switched on, has not expired and rests on enough Gameweeks of evidence, and its effect is
capped (per Lesson and in total per player).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from fpl_agent.plan import Projection
from fpl_agent.snapshot import Snapshot

MAX_ADJUSTMENT = 0.15  # each Lesson, and all Lessons together, move a Projection at most 15%
MIN_EVIDENCE_GWS = 3


@dataclass(frozen=True)
class Lesson:
    id: str
    scope: Literal["player", "team", "position"]
    target: int  # player id, club id or position id (from the Snapshot)
    factor: float  # relative change, e.g. -0.1 lowers the Projection by 10%
    evidence_gws: int
    expires_gw: int  # last Gameweek the Lesson applies to
    enabled: bool = True
    note: str = ""

    def applies(self, gameweek: int) -> bool:
        enough = self.evidence_gws >= MIN_EVIDENCE_GWS
        return self.enabled and enough and gameweek <= self.expires_gw


def _cap(x: float) -> float:
    return max(-MAX_ADJUSTMENT, min(MAX_ADJUSTMENT, x))


def lesson_effects(lessons: list[Lesson], snap: Snapshot) -> dict[int, tuple[float, list[Lesson]]]:
    """Each affected player's Projection multiplier and the active Lessons behind it."""
    active = [le for le in lessons if le.applies(snap.gameweek)]
    key = {"player": "id", "team": "team", "position": "element_type"}
    out: dict[int, tuple[float, list[Lesson]]] = {}
    for p in snap.bootstrap["elements"]:
        hits = [le for le in active if p[key[le.scope]] == le.target]
        if hits:
            out[p["id"]] = (1.0 + _cap(sum(_cap(le.factor) for le in hits)), hits)
    return out


def apply_lessons(
    projections: dict[int, Projection], lessons: list[Lesson], snap: Snapshot
) -> tuple[dict[int, Projection], list[str]]:
    """Adjusted Projections and the ids of the Lessons that applied."""
    effects = lesson_effects(lessons, snap)
    if not effects:
        return projections, []
    used = {le.id for _, hits in effects.values() for le in hits}
    out = dict(projections)
    for pid, (m, _) in effects.items():
        if pid in out:
            pr = out[pid]
            out[pid] = replace(pr, by_gameweek={g: v * m for g, v in pr.by_gameweek.items()})
    return out, sorted(used)
