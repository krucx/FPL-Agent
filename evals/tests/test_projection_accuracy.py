"""Projection accuracy replay: what it measures, and that it finds the fault it was written for."""

import pytest
from fpl_agent.history_replay import snapshot_from_history
from history_fixture import workflow_history

from fpl_evals.projection_accuracy import (
    Row,
    after,
    before,
    errors,
    held_out_cut,
    report,
    rows_for,
)


def live(points: int = 2):
    """Every player plays 90 minutes and scores his appearance points only."""
    return {
        "elements": [
            {
                "id": pid,
                "stats": {"minutes": 90, "total_points": points},
                "explain": [{"stats": [{"identifier": "minutes", "points": points}]}],
            }
            for pid in range(1, 16)
        ]
    }


def replayed(gameweek: int) -> list[Row]:
    snapshot = snapshot_from_history(gameweek, workflow_history(gameweek).raw)
    return rows_for(snapshot, live(), club_strength=True)


def test_an_ever_present_is_expected_to_earn_two_appearance_points_not_four() -> None:
    home = next(row for row in replayed(3) if row.player["team"] == 1)
    # Every home fixture adds 6% to every term.
    assert home.terms["Appearance"] == pytest.approx(2 * 1.06)
    assert home.terms_before["Appearance"] == pytest.approx(4 * 1.06)
    assert home.before - home.after == pytest.approx(0.3 * 2 * 1.06)
    assert home.expected_minutes == 90


def test_the_terms_add_up_to_the_projection() -> None:
    for row in replayed(3):
        model = sum(row.terms[name] for name in ("Appearance", "Goals and assists", "Clean sheets"))
        blend = 0.4 * row.terms["Form"] + 0.3 * row.terms["Points per game"] + 0.3 * model
        assert row.after == pytest.approx(blend)


def row(gameweek: int, projected: float, points: int) -> Row:
    player = {"element_type": 3, "now_cost": 50}
    return Row(gameweek, player, ((True, 3),), projected, projected, {}, {}, 90.0, 90, points, {})


def test_errors_are_signed_so_a_high_projection_has_a_positive_bias() -> None:
    result = errors([row(6, 5, 2), row(6, 3, 4)], after)
    assert (result["bias"], result["mae"]) == (1, 2)
    assert result["rmse"] == pytest.approx(5**0.5)


def test_a_held_out_cut_never_uses_the_gameweek_it_is_scored_on() -> None:
    rows = [row(6, 4, 2), row(7, 4, 4)]
    cut, chosen = held_out_cut(rows, before)
    # GW6 alone asks for a 50% cut and GW7 for none, so each gets the other's.
    assert chosen == [0, 0.5]
    assert [cut(r) for r in rows] == [4, 2]


def test_the_command_reports_the_chosen_gameweeks_only(monkeypatch, tmp_path, capsys) -> None:
    from fpl_evals import cli, projection_accuracy

    asked = {}

    def replay(_client, _cache, **options):
        asked.update(options)
        return [*replayed(3), *replayed(4)]

    monkeypatch.setattr(projection_accuracy, "replay", replay)
    monkeypatch.setattr(projection_accuracy, "saved_live", lambda *_, **__: [(4, replayed(4), {})])

    command = ["--data-dir", str(tmp_path), "projections", "--gameweeks", "3-4"]
    assert cli.main(command, client=object()) == 0
    assert asked == {"club_strength": True, "prior": False, "gameweeks": [3, 4]}
    assert "### Saved Snapshot of GW4" in capsys.readouterr().out


def test_the_report_has_every_split_and_term() -> None:
    text = report([*replayed(3), *replayed(4)])
    for name in ("Played 60+", "Fixture difficulty", "Expected minutes", "Clean sheets", "Bonus"):
        assert name in text


def test_one_gameweek_alone_can_be_reported() -> None:
    assert "Before, held-out cut (0% to 0%)" in report(replayed(3))
