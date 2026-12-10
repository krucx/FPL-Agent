"""Lessons: bounded, expiring adjustments to Projections."""

from __future__ import annotations

import pytest
from wf_support import league_snapshot

from fpl_agent.plan import project
from fpl_agent.workflow import Lesson, apply_lessons
from fpl_agent.workflow.lessons import LessonEvidence, derive_lessons
from plan_helpers import GW, MID

SNAP = league_snapshot()
PROJ = project(SNAP)


def lesson(**kw: object) -> Lesson:
    base: dict[str, object] = {
        "id": "l1",
        "team": 1,
        "club": "Arsenal",
        "positions": [MID],
        "factor": -0.1,
        "evidence_gws": 4,
        "projected": 40.0,
        "actual": 30,
        "expires_gw": GW,
    }
    return Lesson(**{**base, **kw})  # type: ignore[arg-type]


def ratio(adjusted: dict[int, object], pid: int) -> float:
    return adjusted[pid].total / PROJ[pid].total  # type: ignore[attr-defined]


def test_no_lessons_leaves_projections_alone() -> None:
    assert apply_lessons(PROJ, [], SNAP) == (PROJ, [])


def test_a_lesson_scales_its_target() -> None:
    adjusted, used = apply_lessons(PROJ, [lesson()], SNAP)

    assert ratio(adjusted, 15) == pytest.approx(0.9)
    assert ratio(adjusted, 25) == pytest.approx(1.0)
    assert used == ["l1"]


def test_adjustments_are_capped_at_15_percent_in_total() -> None:
    lessons = [
        lesson(id="a", factor=0.5),
        lesson(id="b", factor=0.1),
    ]
    adjusted, _ = apply_lessons(PROJ, lessons, SNAP)

    assert ratio(adjusted, 15) == pytest.approx(1.15)


@pytest.mark.parametrize("kw", [{"enabled": False}, {"expires_gw": GW - 1}])
def test_ignored_or_expired_lessons_do_not_apply(kw: dict[str, object]) -> None:
    adjusted, used = apply_lessons(PROJ, [lesson(**kw)], SNAP)

    assert used == []
    assert ratio(adjusted, 15) == pytest.approx(1.0)


# ---- Which Lessons are kept -----------------------------------------------------------------


def weeks(
    team: int,
    position: int,
    actuals: list[int],
    *,
    projected: float = 20,
    agrees: list[bool] | None = None,
    start: int = 10,
) -> dict[int, list[LessonEvidence]]:
    """One group's evidence from Gameweek `start`; the underlying numbers agree by default."""
    out = {}
    for i, actual in enumerate(actuals):
        side = 1.0 if actual > projected else -1.0
        delta = side if agrees is None or agrees[i] else -side
        row = LessonEvidence(team, f"Club{team}", position, projected, actual, delta)
        out[start + i] = [row]
    return out


def league(*groups: dict[int, list[LessonEvidence]]) -> dict[int, list[LessonEvidence]]:
    return {gw: [row for g in groups for row in g.get(gw, [])] for gw in sorted(groups[0])}


def test_three_supporting_gameweeks_of_five_are_not_enough() -> None:
    assert derive_lessons(weeks(1, 3, [30, 30, 30, 10, 10])) == []
    assert [le.evidence_gws for le in derive_lessons(weeks(1, 3, [30, 30, 30, 30, 10]))] == [4]


def test_a_gameweek_counts_only_when_the_underlying_numbers_agree() -> None:
    assert derive_lessons(weeks(1, 3, [30] * 5, agrees=[True, True, True, False, False])) == []


def test_the_effect_uses_every_gameweek_and_shrinks_towards_none() -> None:
    # 118 scored against 100 projected, with 50 projected points of no effect added: 18 / 150.
    [lesson] = derive_lessons(weeks(1, 3, [26, 26, 26, 26, 14]))
    assert lesson.factor == pytest.approx(0.12)
    assert (lesson.projected, lesson.actual) == (100, 118)
    [capped] = derive_lessons(weeks(1, 3, [40] * 5))
    assert capped.factor == 0.15


def test_an_immaterial_effect_makes_no_lesson() -> None:
    assert derive_lessons(weeks(1, 3, [21] * 5)) == []  # 5 / 150 is 3%


def test_a_club_says_one_thing_about_its_defence_and_one_about_its_attack() -> None:
    lessons = derive_lessons(
        league(*(weeks(1, position, [10] * 5) for position in (1, 2)), weeks(1, 3, [30] * 5))
    )
    assert sorted((le.positions, le.factor < 0) for le in lessons) == [([1, 2], True), ([3], False)]
    defence = next(le for le in lessons if le.positions == [1, 2])
    assert (defence.projected, defence.actual) == (200, 100)
    assert defence.note == (
        "Club1 GK and DEF -15%: below projection in 5 of the last 5 Gameweeks, "
        "goals conceded against xGC agrees"
    )


def test_opposite_directions_are_not_merged() -> None:
    lessons = derive_lessons(league(weeks(1, 3, [30] * 5), weeks(1, 4, [10] * 5)))
    assert sorted(le.positions for le in lessons) == [[3], [4]]


def test_only_the_eight_strongest_are_kept_though_all_reach_the_cap() -> None:
    groups = [weeks(team, 3, [40 + team] * 5) for team in range(1, 13)]
    lessons = derive_lessons(league(*groups))
    assert [le.team for le in lessons] == [12, 11, 10, 9, 8, 7, 6, 5]
    assert {le.factor for le in lessons} == {0.15}


def test_more_projected_points_rank_above_the_same_ratio_on_few() -> None:
    thin, solid = weeks(1, 4, [2] * 5, projected=4), weeks(2, 4, [10] * 5)
    assert [le.team for le in derive_lessons(league(thin, solid))] == [2, 1]


def test_each_gameweek_replaces_the_set() -> None:
    first = weeks(1, 3, [30] * 5)
    assert [le.team for le in derive_lessons(first)] == [1]
    # Two poor Gameweeks contradict it, and another group earns its place.
    later = weeks(1, 3, [30] * 5 + [10, 10]), weeks(2, 3, [20, 20] + [30] * 5)
    assert [le.team for le in derive_lessons(league(*later))] == [2]
    assert derive_lessons({}) == []
