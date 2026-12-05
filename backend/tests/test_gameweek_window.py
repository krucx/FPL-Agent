"""Which Gameweek is locked and in play, and which one the Plan targets, from FPL's events."""

import pytest

from conftest import load
from fpl_agent.rules import gameweek_window
from gw_phases import (
    AFTER_FINISH,
    BEFORE_DEADLINE,
    DURING_LIVE,
    GW15_DEADLINE,
    JUST_AFTER_DEADLINE,
    set_phase,
)


def boot(phase: str) -> dict:
    data = load("bootstrap-static.json")
    set_phase(data["events"], phase)  # type: ignore[index]
    return data  # type: ignore[return-value]


def test_before_the_deadline_the_plan_targets_the_next_gameweek_and_nothing_is_locked():
    w = gameweek_window(boot("before"), now=BEFORE_DEADLINE)
    assert (w.target, w.in_play, w.opening) == (14, None, False)


def test_just_after_the_deadline_fpl_lags_and_the_following_gameweek_is_not_open_yet():
    w = gameweek_window(boot("lagging"), now=JUST_AFTER_DEADLINE)
    assert (w.target, w.in_play, w.opening) == (15, 14, True)
    assert w.target_deadline == GW15_DEADLINE


def test_during_the_live_gameweek_the_plan_targets_the_next_one_and_the_live_one_is_locked():
    w = gameweek_window(boot("live"), now=DURING_LIVE)
    assert (w.target, w.in_play, w.opening) == (15, 14, False)
    assert w.target_deadline == GW15_DEADLINE


def test_after_the_live_gameweek_finishes_nothing_is_in_play_and_the_target_stays():
    w = gameweek_window(boot("finished"), now=AFTER_FINISH)
    assert (w.target, w.in_play, w.opening) == (15, None, False)


@pytest.mark.parametrize("phase", ["before", "live"])
def test_no_next_gameweek_means_no_target(phase):
    data = boot(phase)
    for e in data["events"]:
        e["is_next"] = False
    assert gameweek_window(data, now=BEFORE_DEADLINE).target is None
