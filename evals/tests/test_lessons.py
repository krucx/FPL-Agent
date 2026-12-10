"""The Lesson accuracy replay: only earlier Gameweeks inform a Gameweek's Lessons."""

import pytest
from fpl_agent.workflow.lessons import LessonEvidence

from fpl_evals.lessons import Replay, current_rule, first_rule, report, score


def season(actuals: dict[int, int]) -> Replay:
    """One club's midfielder, projected 20 every Gameweek, and one who always scores his 20."""
    return Replay(
        {
            gw: [
                LessonEvidence(1, "Club1", 3, 20, points, 1.0 if points > 20 else -1.0),
                LessonEvidence(2, "Club2", 3, 20, 20, 0.0),
            ]
            for gw, points in actuals.items()
        },
        {gw: [(1, 3, 20.0, points), (2, 3, 20.0, 20)] for gw, points in actuals.items()},
    )


@pytest.mark.parametrize("rule", [current_rule, first_rule])
def test_a_lasting_trend_lowers_the_error_of_the_affected_player_only(rule) -> None:
    result = score(season({gw: 23 for gw in range(1, 8)}), rule)

    assert result["gameweeks"] == 2
    assert result["affected"]["n"] == 2
    assert result["overall"]["n"] == 4
    assert result["affected"]["rmse_none"] == 3
    assert result["affected"]["rmse"] < 3


def test_the_gameweek_being_scored_never_informs_its_own_lessons() -> None:
    # Level until Gameweek 6: no evidence exists before its Deadline, whatever it then scores.
    result = score(season({**{gw: 20 for gw in range(1, 6)}, 6: 60}), current_rule)
    assert result["affected"] == {"n": 0}


def test_the_first_rule_kept_what_the_current_rule_withdraws() -> None:
    history = season({1: 30, 2: 30, 3: 30, 4: 10, 5: 30, 6: 10, 7: 20}).evidence
    assert first_rule(history, 8)
    assert current_rule(history, 8) == {}


def test_the_report_covers_both_rules_and_the_thresholds() -> None:
    text = report(season({gw: 23 for gw in range(1, 10)}))
    for name in ("First rule", "**Current rule**", "Control", "3 of 5", "at most 12"):
        assert name in text
