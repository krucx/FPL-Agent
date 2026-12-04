from datetime import UTC, datetime

from conftest import load
from fpl_agent.rules import SeasonRules


def test_rules_come_from_the_api_payload():
    rules = SeasonRules.from_bootstrap(load("bootstrap-static.json"))
    assert (rules.squad_size, rules.squad_play, rules.team_limit) == (15, 11, 3)
    assert rules.total_spend == 1000
    assert rules.max_extra_free_transfers == 4
    assert rules.next_gameweek == 14
    assert rules.next_deadline == datetime(2026, 12, 5, 11, 0, tzinfo=UTC)


def test_chips_and_windows_read_from_api():
    rules = SeasonRules.from_bootstrap(load("bootstrap-static.json"))
    names = {c.name for c in rules.chips}
    assert {"wildcard", "freehit", "bboost", "3xc"} <= names
    open_now = {c.name for c in rules.chips_open_for(14)}
    assert {"wildcard", "freehit", "bboost", "3xc"} <= open_now
    wc = [c for c in rules.chips if c.name == "wildcard"]
    assert {(c.start_event, c.stop_event) for c in wc} == {(2, 19), (20, 38)}
    assert [c.name for c in rules.chips_open_for(20) if c.name == "wildcard"] == ["wildcard"]
    assert all(c.start_event <= 14 <= c.stop_event for c in rules.chips_open_for(14))


def test_values_change_when_payload_changes():
    data = load("bootstrap-static.json")
    data["game_settings"]["squad_team_limit"] = 4  # type: ignore[index]
    assert SeasonRules.from_bootstrap(data).team_limit == 4


def test_no_next_gameweek_gives_none():
    data = load("bootstrap-static.json")
    for e in data["events"]:  # type: ignore[index]
        e["is_next"] = False
    r = SeasonRules.from_bootstrap(data)
    assert r.next_gameweek is None and r.next_deadline is None
