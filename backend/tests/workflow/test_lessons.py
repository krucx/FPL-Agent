"""Lessons: bounded, expiring adjustments to Projections."""

from __future__ import annotations

import pytest
from wf_support import league_snapshot

from fpl_agent.plan import project
from fpl_agent.workflow import Lesson, apply_lessons
from plan_helpers import GW, MID

SNAP = league_snapshot()
PROJ = project(SNAP)


def lesson(**kw: object) -> Lesson:
    base: dict[str, object] = {
        "id": "l1",
        "scope": "player",
        "target": 14,
        "factor": -0.1,
        "evidence_gws": 3,
        "expires_gw": GW,
    }
    return Lesson(**{**base, **kw})  # type: ignore[arg-type]


def ratio(adjusted: dict[int, object], pid: int) -> float:
    return adjusted[pid].total / PROJ[pid].total  # type: ignore[attr-defined]


def test_no_lessons_leaves_projections_alone() -> None:
    assert apply_lessons(PROJ, [], SNAP) == (PROJ, [])


def test_a_lesson_scales_its_target() -> None:
    adjusted, used = apply_lessons(PROJ, [lesson()], SNAP)

    assert ratio(adjusted, 14) == pytest.approx(0.9)
    assert ratio(adjusted, 24) == pytest.approx(1.0)
    assert used == ["l1"]


def test_adjustments_are_capped_at_15_percent_in_total() -> None:
    lessons = [
        lesson(id="a", factor=0.5),
        lesson(id="b", scope="position", target=MID, factor=0.1),
    ]
    adjusted, _ = apply_lessons(PROJ, lessons, SNAP)

    assert ratio(adjusted, 14) == pytest.approx(1.15)


@pytest.mark.parametrize("kw", [{"enabled": False}, {"expires_gw": GW - 1}, {"evidence_gws": 2}])
def test_switched_off_expired_or_thin_lessons_do_not_apply(kw: dict[str, object]) -> None:
    adjusted, used = apply_lessons(PROJ, [lesson(**kw)], SNAP)

    assert used == []
    assert ratio(adjusted, 14) == pytest.approx(1.0)
