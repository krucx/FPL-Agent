import pytest

from fpl_agent.plan import project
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


def test_risk_aversion_discounts_doubtful_players_only():
    players = universe()
    players[1].update(status="d", chance_of_playing_next_round=75)
    neutral, averse = proj(players), proj(players, risk_aversion=1.0)
    assert averse[players[1]["id"]].by_gameweek[GW] < neutral[players[1]["id"]].by_gameweek[GW]
    assert averse[31].by_gameweek[GW] == neutral[31].by_gameweek[GW]
