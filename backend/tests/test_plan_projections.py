import pytest

from fpl_agent.fpl_client import FplResponse
from fpl_agent.plan import project
from fpl_agent.prior import PlayerPrior
from plan_helpers import DEF, GW, MID, fixtures, owned_players, player, snapshot, universe


def proj(players=None, fix=None, **kw):
    return project(snapshot(players, fix), **kw)


def test_horizon_default_is_five_gameweeks():
    p = proj()[11]
    assert sorted(p.by_gameweek) == list(range(GW, GW + 5))


def test_horizon_is_configurable_and_stops_at_season_end():
    assert len(proj(horizon=3)[11].by_gameweek) == 3
    assert len(proj(horizon=99)[11].by_gameweek) == 38 - GW + 1


def test_blank_gameweek_projects_zero():
    p = proj(fix=fixtures(blanks={1: [GW + 1]}))
    assert p[11].by_gameweek[GW + 1] == 0.0  # club 1 blanks
    assert p[11].by_gameweek[GW] > 0
    assert p[31].by_gameweek[GW + 1] > 0  # other clubs unaffected


def test_double_gameweek_roughly_doubles():
    p = proj(fix=fixtures(doubles={1: [GW]}))
    assert p[11].by_gameweek[GW] == pytest.approx(2 * p[11].by_gameweek[GW + 2], rel=0.01)


def test_home_beats_away_and_easy_beats_hard():
    fx = fixtures()
    for f in fx:
        if f["event"] == GW and f["team_h"] == 1:
            f["team_h_difficulty"], f["team_a_difficulty"] = 2, 4
    p = proj(fix=fx)
    assert p[11].by_gameweek[GW] > p[21].by_gameweek[GW]  # home, easier
    assert p[11].by_gameweek[GW] > p[11].by_gameweek[GW + 2]  # same club, harder away/home mix


def test_availability_comes_from_status_and_chance_fields():
    players = universe()
    base = proj(players)[11].by_gameweek[GW]
    for pl in players:
        if pl["id"] == 11:
            pl.update(status="i", chance_of_playing_next_round=0, news="Knee injury")
        if pl["id"] == 12:
            pl.update(status="d", chance_of_playing_next_round=50, news="Knock")
        if pl["id"] == 13:
            pl.update(status="u")
    p = proj(players)
    assert p[11].by_gameweek[GW] == 0.0
    assert p[13].by_gameweek[GW + 3] == 0.0
    assert p[12].by_gameweek[GW] == pytest.approx(0.5 * base, rel=0.05)
    assert p[12].by_gameweek[GW + 1] > 0.9 * base * 0.94  # doubtful only for the next GW
    assert p[12].chance == 0.5


def test_news_text_alone_never_changes_a_projection():
    players = universe()
    base = proj(players)[11].by_gameweek[GW]
    for pl in players:
        if pl["id"] == 11:
            pl["news"] = "Ruled out for six weeks"
    assert proj(players)[11].by_gameweek[GW] == base


def test_form_xg_and_xa_raise_the_projection():
    players = universe()
    players.append(
        player(900, 3, MID, ppg=2.0, expected_goals_per_90="0.6", expected_assists_per_90="0.3")
    )
    players.append(player(901, 3, MID, ppg=2.0))
    players.append(player(902, 3, DEF, ppg=2.0, clean_sheets=8, minutes=900))
    players.append(player(903, 3, DEF, ppg=2.0, minutes=900))
    p = proj(players)
    assert p[900].total > p[901].total
    assert p[902].total > p[903].total
    assert proj(owned_players(players))[11].total > p[901].total


def test_start_minutes_mode_uses_separate_start_and_substitute_cases():
    players = universe()
    for pl in players:
        if pl["id"] == 11:
            pl.update(
                minutes=1800,
                starts=10,
                clean_sheets=0,
                form="8",
                points_per_game="8",
                expected_goals_per_90="0.4",
                recent_minutes_profile={
                    "start_rate": 1.0,
                    "sub_rate": 0.0,
                    "start_minutes": 90.0,
                    "sub_minutes": 0.0,
                    "start_60_rate": 1.0,
                    "sub_60_rate": 0.0,
                },
            )
        elif pl["id"] == 12:
            pl.update(
                minutes=1800,
                starts=0,
                clean_sheets=0,
                form="8",
                points_per_game="8",
                expected_goals_per_90="0.4",
                recent_minutes_profile={
                    "start_rate": 0.0,
                    "sub_rate": 1.0,
                    "start_minutes": 0.0,
                    "sub_minutes": 20.0,
                    "start_60_rate": 0.0,
                    "sub_60_rate": 0.0,
                },
            )
    test_snapshot = snapshot(players)
    for event in test_snapshot.bootstrap["events"]:
        event["finished"] = event["id"] < GW
    legacy = project(test_snapshot)
    starts_based = project(test_snapshot, minutes_from_starts=True)
    assert legacy[11].total == pytest.approx(legacy[12].total)
    assert starts_based[11].total > starts_based[12].total


def test_appearance_points_follow_fpl_scoring():
    """FPL pays 2 points for 60 minutes or more and 1 for fewer, not 4 and 2."""
    profiles = {
        11: {"start_rate": 1.0, "start_minutes": 90.0, "start_60_rate": 1.0},
        12: {"sub_rate": 1.0, "sub_minutes": 20.0},
    }
    players = universe()
    for pl in players:
        if pl["id"] in profiles:
            pl.update(
                minutes=90 * (GW - 1),
                clean_sheets=0,
                form="0",
                points_per_game="0",
                expected_goals_per_90="0",
                expected_assists_per_90="0",
                recent_minutes_profile=profiles[pl["id"]],
            )
    snap = snapshot(players)
    for event in snap.bootstrap["events"]:
        event["finished"] = event["id"] < GW
    # Appearance points are all either player has, so the season-minutes method, which gives an
    # ever-present player 2 points, must agree for the one who plays every minute.
    season_minutes = project(snap)[11].total
    starts_based = project(snap, minutes_from_starts=True)
    assert starts_based[11].total == pytest.approx(season_minutes)
    assert starts_based[12].total == pytest.approx(season_minutes / 2)


def test_start_minutes_mode_reads_only_the_recent_live_rows_in_the_snapshot():
    players = universe()
    for pl in players:
        if pl["id"] in (11, 12):
            pl.update(minutes=180, form="8", points_per_game="8", expected_goals_per_90="0.4")
    snap = snapshot(players)
    for event in snap.bootstrap["events"]:
        event["finished"] = event["id"] < GW
    started = {
        "elements": [
            {"id": 11, "stats": {"starts": 1, "minutes": 90}},
            {"id": 12, "stats": {"starts": 0, "minutes": 0}},
        ]
    }
    substituted = {
        "elements": [
            {"id": 11, "stats": {"starts": 0, "minutes": 0}},
            {"id": 12, "stats": {"starts": 0, "minutes": 20}},
        ]
    }
    for gameweek, body in ((GW - 2, started), (GW - 1, substituted)):
        snap.responses[f"/event/{gameweek}/live/"] = FplResponse(
            f"/event/{gameweek}/live/", snap.taken_at, body
        )

    legacy = project(snap)
    starts_based = project(snap, minutes_from_starts=True)

    assert legacy[11].total == pytest.approx(legacy[12].total)
    assert starts_based[11].total > starts_based[12].total


def test_team_strength_blend_uses_snapshot_club_ratings():
    players = universe()
    base_snapshot = snapshot(players)
    teams = base_snapshot.bootstrap["teams"]
    for team in teams:
        team.update(
            strength_attack_home=1000,
            strength_attack_away=1000,
            strength_defence_home=1000,
            strength_defence_away=1000,
        )
    neutral = project(base_snapshot)[11].by_gameweek[GW]
    teams[0].update(strength_attack_home=1300, strength_defence_home=1300)
    teams[1].update(strength_defence_away=700, strength_attack_away=700)
    for fixture in base_snapshot.fixtures:
        if fixture["event"] == GW + 1 and 3 in (fixture["team_h"], fixture["team_a"]):
            fixture["team_h_difficulty"], fixture["team_a_difficulty"] = 1, 5
    strengthened = project(base_snapshot, team_strength=True)[11].by_gameweek[GW]
    assert strengthened > neutral


def test_risk_aversion_discounts_doubtful_players_only():
    players = universe()
    players[1].update(status="d", chance_of_playing_next_round=75)
    neutral, averse = proj(players), proj(players, risk_aversion=1.0)
    assert averse[players[1]["id"]].by_gameweek[GW] < neutral[players[1]["id"]].by_gameweek[GW]
    assert averse[31].by_gameweek[GW] == neutral[31].by_gameweek[GW]


def steady_snapshot(**changes):
    """Ten Gameweeks played; only defenders 11, 12 and 13 did, for 180 points in 30 full matches.

    The average at their position and price is therefore 6 points a match. Player 11 scores 10.
    """
    players = universe()
    for pl in players:
        if pl["id"] in (11, 12, 13):
            ppg = 10 if pl["id"] == 11 else 4
            pl.update(minutes=900, total_points=10 * ppg, form=str(ppg), points_per_game=str(ppg))
        if pl["id"] == 11:
            pl.update(changes)
    past = [
        {"event": gw, "team_h": 1, "team_a": 2, "kickoff_time": f"2026-{day}T15:00:00Z"}
        for gw, day in enumerate(
            ("10-24", "10-31", "11-07", "11-14", "11-21", "11-28", "12-02"), start=4
        )
    ]
    snap = snapshot(players, [*past, *fixtures()])
    for event in snap.bootstrap["events"]:
        event["finished"] = event["id"] <= 10
    return snap


def test_form_and_points_per_game_are_pulled_to_the_average_by_the_matches_behind_them():
    # Points per game, 10 matches: (10 * 10 + 10 * 6) / 20 = 8.
    # Form, the club's 5 matches of the last 30 days: (5 * 10 + 10 * 6) / 15 = 7.33.
    # 0.4 * 7.33 + 0.3 * 8 + 0.3 * 2 appearance points = 5.93, and 6% more at home.
    assert project(steady_snapshot())[11].by_gameweek[GW] == pytest.approx(6.2893, abs=1e-4)


def test_the_average_is_for_the_minutes_a_player_is_expected_to_get():
    half = {"sub_rate": 1.0, "sub_minutes": 45.0}
    snap = steady_snapshot(recent_minutes_profile=half)
    # The average is 3 in 45 minutes: 0.4 * 80 / 15 + 0.3 * 130 / 20 + 0.3 * 1 = 4.38.
    projected = project(snap, minutes_from_starts=True)[11].by_gameweek[GW]
    assert projected == pytest.approx(4.6463, abs=1e-4)


def test_last_seasons_prior_is_blended_after_the_pull():
    snap = steady_snapshot().with_priors({11: PlayerPrior(points_per_90=2.0, minutes_share=1.0)})
    # Ten matches played give the prior a third: 0.4 * 5.56 + 0.3 * 6 + 0.3 * 2 = 4.62.
    assert project(snap)[11].by_gameweek[GW] == pytest.approx(4.8996, abs=1e-4)
