"""The history replay sees only what FPL showed before the replayed Gameweek's Deadline."""

import copy

from fpl_evals.runner import HistoryReplay
from fpl_evals.workflow import _snapshot_from_history

GAMEWEEK = 5


def _row(round_, minutes, points, *, fixture=None, value=60):
    return {
        "round": round_,
        "fixture": fixture or round_,
        "was_home": True,
        "kickoff_time": f"2026-09-{round_:02d}T14:00:00Z",
        "minutes": minutes,
        "total_points": points,
        "clean_sheets": 0,
        "starts": int(minutes >= 60),
        "expected_goals": "0.20",
        "expected_assists": "0.10",
        "value": value,
    }


def _history(player_rows, *, element_overrides=None, later_results=False):
    """A GW5 replay. ``later_results`` fills in what FPL only knew after the Deadline."""
    element = {
        "id": 1,
        "code": 101,
        "web_name": "Mid",
        "element_type": 3,
        "team": 1,
        "now_cost": 60,
        "status": "a",
        "chance_of_playing_next_round": None,
    }
    element.update(element_overrides or {})
    events = [
        {
            "id": gw,
            "name": f"Gameweek {gw}",
            "deadline_time": f"2026-09-{gw:02d}T10:00:00Z",
            "finished": gw < GAMEWEEK or later_results,
            "data_checked": gw < GAMEWEEK or later_results,
            "is_current": gw == (14 if later_results else GAMEWEEK - 1),
            "is_previous": False,
            "is_next": False,
            # Stats FPL publishes once a Gameweek finishes.
            **(
                {"highest_score": 100 + gw, "most_captained": 1}
                if gw < GAMEWEEK or later_results
                else {}
            ),
        }
        for gw in range(1, 9)
    ]
    fixtures = [
        {
            "id": gw,
            "event": gw,
            "team_h": 1,
            "team_a": 2,
            "team_h_difficulty": 3,
            "team_a_difficulty": 3,
            "finished": gw < GAMEWEEK or later_results,
            "team_h_score": 1 if gw < GAMEWEEK or later_results else None,
            "team_a_score": 0 if gw < GAMEWEEK or later_results else None,
        }
        for gw in range(1, 9)
    ]
    teams = [
        {"id": 1, "name": "Home", "short_name": "HOM", "code": 1, "strength": 4},
        {"id": 2, "name": "Away", "short_name": "AWA", "code": 2, "strength": 3},
    ]
    if later_results:
        teams[0].update({"played": 14, "win": 10, "points": 31, "position": 1})
    return HistoryReplay(
        2026,
        2026,
        GAMEWEEK,
        {1: 15},
        {1: 90},
        raw={
            "bootstrap": {"events": events, "elements": [element], "teams": teams},
            "fixtures": fixtures,
            "candidate_ids": [1],
            "player_history": {1: player_rows},
        },
    )


def _view(history):
    snapshot = _snapshot_from_history(history)
    return snapshot.gameweek, snapshot.bootstrap, snapshot.fixtures


def test_replay_snapshot_does_not_change_when_target_and_later_gameweek_data_change():
    before = [_row(1, 90, 6), _row(2, 90, 2), _row(3, 0, 0), _row(4, 90, 8)]
    later = [_row(5, 90, 15, value=63), _row(6, 0, 0, value=64), _row(7, 0, 0, value=64)]
    pre_deadline = _history(before)
    # Today's FPL data: later rows, a fresh injury, new season totals, finished events,
    # final scores and an updated league table.
    today = _history(
        before + later,
        element_overrides={
            "status": "i",
            "chance_of_playing_next_round": 0,
            "chance_of_playing_this_round": 0,
            "news": "Knee injury - expected back mid-December",
            "now_cost": 64,
            "form": "9.0",
            "points_per_game": "7.1",
            "total_points": 99,
            "minutes": 1260,
            "starts": 14,
            "ep_next": "8.5",
            "selected_by_percent": "45.0",
            "expected_goals_per_90": "0.9",
        },
        later_results=True,
    )

    assert _view(today) == _view(pre_deadline)


def test_replay_snapshot_marks_only_earlier_gameweeks_finished():
    snapshot = _snapshot_from_history(
        _history([_row(1, 90, 6), _row(2, 90, 2)], later_results=True)
    )

    finished = [event["id"] for event in snapshot.bootstrap["events"] if event["finished"]]
    assert finished == [1, 2, 3, 4]
    assert [e["id"] for e in snapshot.bootstrap["events"] if e["is_next"]] == [GAMEWEEK]
    assert [e["id"] for e in snapshot.bootstrap["events"] if e["is_current"]] == [GAMEWEEK - 1]


def _availability(rows):
    element = _snapshot_from_history(_history(rows)).bootstrap["elements"][0]
    return element["status"], element["chance_of_playing_next_round"]


def test_player_who_played_the_last_match_is_available():
    assert _availability([_row(1, 0, 0), _row(2, 0, 0), _row(3, 0, 0), _row(4, 30, 1)]) == (
        "a",
        None,
    )


def test_player_who_missed_the_last_match_is_doubtful_by_recent_appearances():
    assert _availability([_row(1, 90, 2), _row(2, 90, 2), _row(3, 90, 2), _row(4, 0, 0)]) == (
        "d",
        75,
    )
    assert _availability([_row(1, 90, 2), _row(2, 90, 2), _row(3, 0, 0), _row(4, 0, 0)]) == (
        "d",
        25,
    )
    assert _availability([_row(1, 90, 2), _row(2, 0, 0), _row(3, 0, 0), _row(4, 0, 0)]) == (
        "d",
        0,
    )


def test_season_totals_come_from_earlier_gameweeks_only():
    rows = [_row(1, 90, 6), _row(2, 90, 2), _row(3, 0, 0), _row(4, 90, 8)]
    history = _history(rows + [_row(5, 90, 15), _row(6, 90, 12)])

    element = _snapshot_from_history(history).bootstrap["elements"][0]

    assert element["minutes"] == 270
    assert element["total_points"] == 16
    assert element["starts"] == 3


def test_form_and_points_per_game_are_averaged_as_fpl_does():
    """Checked on FPL's own figures in the saved GW14 and GW15 Snapshots (every player equal).

    Points per game counts the matches played; form counts every club match in the last 30 days.
    """
    rows = [_row(1, 90, 6), _row(2, 90, 2), _row(3, 0, 0), _row(4, 90, 8)]
    rows[0]["kickoff_time"] = "2026-08-05T14:00:00Z"  # 31 days before the GW5 Deadline

    element = _snapshot_from_history(_history(rows)).bootstrap["elements"][0]

    assert element["points_per_game"] == "5.3"  # 16 points in 3 appearances
    assert element["form"] == "3.3"  # 10 points in 3 club matches, one of them missed


def test_minutes_profile_uses_only_pre_deadline_rows_and_recency_weights():
    pre_deadline = [_row(1, 90, 6), _row(2, 20, 1), _row(3, 90, 8), _row(4, 30, 1)]
    today_rows = pre_deadline + [_row(5, 90, 15), _row(6, 90, 12)]
    before = _snapshot_from_history(_history(pre_deadline)).bootstrap["elements"][0]
    today = _snapshot_from_history(_history(today_rows, later_results=True)).bootstrap["elements"][
        0
    ]

    assert before["recent_minutes_profile"] == today["recent_minutes_profile"]
    assert before["recent_minutes_profile"] == {
        "start_rate": 0.4,
        "sub_rate": 0.6,
        "start_minutes": 90.0,
        "sub_minutes": 26.666666666666668,
        "start_60_rate": 1.0,
        "sub_60_rate": 0.0,
    }


def test_minutes_profile_waits_for_two_gameweeks_and_excludes_target_week():
    before = _snapshot_from_history(_history([_row(4, 90, 6)]))
    assert "recent_minutes_profile" not in before.bootstrap["elements"][0]


def test_blind_availability_keeps_the_round_three_assumption():
    history = _history([_row(1, 90, 2), _row(2, 0, 0), _row(3, 0, 0), _row(4, 0, 0)])

    element = _snapshot_from_history(history, availability="blind").bootstrap["elements"][0]

    assert (element["status"], element["chance_of_playing_next_round"]) == ("a", 100)


def test_original_history_is_not_modified():
    history = _history([_row(1, 90, 6)], later_results=True)
    original = copy.deepcopy(history.raw)

    _snapshot_from_history(history)

    assert history.raw == original


class _FakeFpl:
    """FPL's public endpoints for a 30-midfielder season, GW1-3 finished."""

    def __init__(self, players=30):
        self.players = players

    def get(self, path):
        return type("Response", (), {"body": self._body(path)})()

    def _body(self, path):
        if path == "/bootstrap-static/":
            return {
                "events": [
                    {"id": gw, "finished": True, "deadline_time": f"2026-08-{gw + 10}T10:00:00Z"}
                    for gw in (1, 2, 3)
                ],
                "elements": [{"id": i, "element_type": 3} for i in range(1, self.players + 1)],
            }
        if path == "/event/3/live/":
            return {"elements": [{"id": 1, "stats": {"total_points": 20, "minutes": 90}}]}
        if path.startswith("/element-summary/"):
            player_id = int(path.split("/")[2])
            return {
                "history": [
                    {"round": gw, "total_points": player_id % 7 + gw, "minutes": 90}
                    for gw in (1, 2, 3)
                ]
            }
        if path == "/fixtures/":
            return []
        if path == "/entry/7/history/":
            return {"current": [{"event": 3, "points": 61}]}
        if path == "/entry/7/transfers/":
            return []
        if path.startswith("/entry/7/event/"):
            gameweek = int(path.split("/")[4])
            return {"picks": [{"element": gameweek, "position": 1}]}
        raise AssertionError(path)


def test_replay_offers_every_player_with_earlier_matches_like_a_live_run():
    from fpl_evals.history import HistoryReplaySource

    history = HistoryReplaySource(_FakeFpl(players=30)).load(3)

    # A live Run's Snapshot holds every player; the optimiser then keeps its own top 25 per
    # position. The replay no longer pre-filters to a handful per position.
    assert history.raw["candidate_ids"] == list(range(1, 31))
    assert all(row["round"] < 3 for rows in history.raw["player_history"].values() for row in rows)


def test_gameweek_one_is_skipped_with_its_reason():
    import pytest

    from fpl_evals.history import HistoryReplaySource

    with pytest.raises(ValueError, match="Gameweek 1 has no prior squad"):
        HistoryReplaySource(_FakeFpl()).load(1, team_id=7)


def test_replay_keeps_the_owners_target_picks_for_scoring_only():
    from fpl_evals.history import HistoryReplaySource

    history = HistoryReplaySource(_FakeFpl()).load(3, team_id=7)

    assert history.raw["picks_before_gameweek"] == {"picks": [{"element": 2, "position": 1}]}
    assert history.raw["picks_for_gameweek"] == {"picks": [{"element": 3, "position": 1}]}
    assert history.owner_override_points == 61


def test_prior_variant_attaches_previous_season_priors_only_when_asked():
    history = _history([_row(1, 90, 6), _row(2, 90, 2)])
    history.raw["history_past"] = {
        1: [{"season_name": "2025/26", "total_points": 180, "minutes": 2700}]
    }
    assert _snapshot_from_history(history).priors == {}
    prior = _snapshot_from_history(history, prior=True).priors[1]
    # 2700 minutes at 6 per 90, with 900 minutes of the band average (4) added
    assert prior.points_per_90 == 5.5
    # Past seasons never change, so the prior cannot leak the replayed Gameweek's outcome.
    history.raw["player_history"][1] += [_row(GAMEWEEK, 90, 20)]
    assert _snapshot_from_history(history, prior=True).priors == {1: prior}


def test_a_player_with_no_previous_history_gets_the_band_average_in_the_replay():
    history = _history([_row(1, 90, 6), _row(2, 90, 2)])
    history.raw["history_past"] = {1: []}
    prior = _snapshot_from_history(history, prior=True).priors[1]
    assert prior.points_per_90 == 4.0  # the only player of that band: 8 points in 180 minutes
