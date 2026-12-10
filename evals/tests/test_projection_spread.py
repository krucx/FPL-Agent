"""The spread replay: what each candidate does, and that a value is never chosen on its own test."""

from dataclasses import replace

import pytest
from fpl_agent.history_replay import snapshot_from_history
from history_fixture import workflow_history

from fpl_evals.projection_spread import (
    CURRENT,
    Player,
    Setting,
    calibration_slope,
    choose,
    held_out,
    players_for,
    project_with,
    pulled_to_average,
    rank_order,
    top_points,
)


def snapshot(**changes):
    """Player 8 differs from four other midfielders of the same price, who score 4 a match."""
    found = snapshot_from_history(4, workflow_history(4).raw)
    next(p for p in found.bootstrap["elements"] if p["id"] == 8).update(changes)
    return found


def player(snap, pid=8):
    return next(p for p in snap.bootstrap["elements"] if p["id"] == pid)


def test_a_figure_from_three_matches_goes_halfway_to_the_average_at_strength_three() -> None:
    before = snapshot(form="10", points_per_game="10", total_points=30)
    after = player(pulled_to_average(before, 3))
    # Five midfielders played three full matches each: (30 + 4 * 12) / 15 = 5.2 points a match.
    assert after["points_per_game"] == pytest.approx((10 + 5.2) / 2)
    assert after["form"] == pytest.approx((10 + 5.2) / 2)
    assert player(before)["form"] == "10"  # the Snapshot itself is untouched


def test_the_average_is_for_the_minutes_a_player_is_expected_to_get() -> None:
    profile = {
        "start_rate": 0.0,
        "sub_rate": 1.0,
        "start_minutes": 0.0,
        "sub_minutes": 45.0,
        "start_60_rate": 0.0,
        "sub_60_rate": 0.0,
    }
    after = player(pulled_to_average(snapshot(form="0", recent_minutes_profile=profile), 3))
    assert after["form"] == pytest.approx(4 / 2 / 2)


def test_the_current_setting_is_the_live_projection() -> None:
    from fpl_agent.plan import project

    snap = snapshot(form="10")
    live = project(snap, horizon=1, use_prior=False, minutes_from_starts=True, team_strength=True)
    assert project_with(snap, CURRENT) == {pid: p.by_gameweek[4] for pid, p in live.items()}
    assert project_with(snap, Setting("Less form", 0.2))[8] < live[8].by_gameweek[4]


A, B = Setting("Less form", 0.2), Setting("Less form", 0.1)


def row(gameweek: int, points: int, **values: float) -> Player:
    projected = {CURRENT: values.get("now", 0.0), A: values["a"], B: values["b"]}
    return Player(gameweek, 1, 3, 50, 90.0, points, projected)


def test_a_value_is_chosen_without_the_gameweek_it_is_scored_on() -> None:
    rows = [row(6, 2, a=2, b=4), row(7, 4, a=2, b=4), row(8, 4, a=2, b=4)]
    assert choose(rows, [A, B]) == B
    # GW6 alone suits A, but it is scored with what GW7 and GW8 choose; they tie to the first.
    assert held_out(rows, [A, B]) == {6: B, 7: A, 8: A}


def test_calibration_slope_is_below_one_when_projections_are_too_spread_out() -> None:
    rows = [row(6, 3, a=2, b=0), row(6, 5, a=6, b=0)]
    assert calibration_slope(rows, A) == pytest.approx(0.5)


def test_rank_order_is_averaged_over_gameweeks_and_shares_tied_ranks() -> None:
    agree = [row(6, points, a=points, b=0) for points in (1, 2, 3)]
    reverse = [row(7, points, a=-points, b=0) for points in (1, 2, 3)]
    assert rank_order(agree, A) == pytest.approx(1)
    assert rank_order(agree + reverse, A) == pytest.approx(0)
    tied = [row(6, points, a=1, b=0) for points in (1, 2)] + [row(6, 3, a=2, b=0)]
    assert rank_order(tied, A) == pytest.approx(3**0.5 / 2)


def test_top_points_are_those_of_the_highest_projections() -> None:
    rows = [row(6, 9, a=1, b=8), row(6, 2, a=7, b=1), row(6, 4, a=6, b=2)]
    assert top_points(rows, A, 1) == 2
    assert top_points(rows, A, 2) == 3


def replayed(gameweek: int):
    snap = snapshot_from_history(gameweek, workflow_history(gameweek).raw)
    live = {"elements": [{"id": pid, "stats": {"total_points": pid % 4}} for pid in range(1, 16)]}
    return [replace(r, price=40 + r.id) for r in players_for(snap, live, prior=False)]


def test_the_command_chooses_on_earlier_and_tests_on_later_gameweeks(
    monkeypatch, tmp_path, capsys
) -> None:
    from fpl_evals import cli, projection_spread

    asked = {}

    def replay(_client, _cache, **options):
        asked.update(options)
        return [*replayed(3), *replayed(4)]

    monkeypatch.setattr(projection_spread, "replay", replay)
    monkeypatch.setattr(projection_spread, "LAST_CHOICE_GAMEWEEK", 3)

    assert cli.main(["--data-dir", str(tmp_path), "spread", "--prior"], client=object()) == 0
    assert asked == {"prior": True, "gameweeks": None}
    printed = capsys.readouterr().out
    assert "Chosen up to GW3, tested on later Gameweeks" in printed
    assert "One Gameweek left out at a time" in printed
