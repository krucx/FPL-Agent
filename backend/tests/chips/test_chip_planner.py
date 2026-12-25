"""Chip windows, double and blank Gameweeks, recommendations and the expiry warning (T9)."""

import json
from dataclasses import replace

from fpl_agent.chips import (
    ChipRules,
    UsedChip,
    advise,
    build_slots,
    load_used_chips,
)
from fpl_agent.llm.grounding import check_grounding
from plan_helpers import GW, OWNED_IDS, fixtures, owned_players, player, snapshot, team, universe

ALL_DOUBLE = {t: [GW] for t in (1, 3, 5, 7)}  # every club in the synthetic league plays twice


def snap_with(players=None, fix=None, *, chips=None):
    s = snapshot(players if players is not None else owned_players(universe()), fix)
    if chips is not None:
        s.bootstrap["chips"] = chips
    return s


def chip(name, start, stop, number=1):
    return {"name": name, "number": number, "start_event": start, "stop_event": stop}


def by_name(report):
    return {a.name: a for a in report.advice}


def assert_schedule_grounding(report, snap):
    assert report.schedule
    assert (
        check_grounding(
            [entry.reason for entry in report.schedule],
            snap,
            allowed_numbers=[entry.value for entry in report.schedule if entry.value is not None],
        )
        == []
    )


# ---- windows and tracking -------------------------------------------------------------------


def test_windows_come_from_the_api_and_track_used_chips():
    s = snap_with()
    slots = build_slots(s.rules.chips, [UsedChip("wildcard", 5)], GW)
    by = {(x.name, x.start): x for x in slots}
    assert by[("wildcard", 2)].status == "used"  # played inside the 2-19 window
    assert by[("wildcard", 20)].status == "upcoming"
    assert by[("bboost", 1)].status == "available"
    assert by[("bboost", 1)].stop == 19
    assert by[("wildcard", 2)].used_event == 5
    assert by[("wildcard", 2)].icon_key == "wildcard"


def test_each_api_window_is_a_distinct_slot_with_its_own_used_gameweek():
    windows = [_c(chip("wildcard", 2, 19)), _c(chip("wildcard", 20, 38))]
    slots = build_slots(windows, [UsedChip("wildcard", 5)], GW)
    assert [(s.start, s.stop, s.status, s.used_event) for s in slots] == [
        (2, 19, "used", 5),
        (20, 38, "upcoming", None),
    ]
    assert [s.icon_key for s in slots] == ["wildcard", "wildcard"]


def test_a_window_that_ended_unused_is_expired():
    s = snap_with()
    slots = build_slots(s.rules.chips, [], 20)
    first = {(x.name, x.start): x for x in slots}
    assert first[("bboost", 1)].status == "expired"
    assert first[("bboost", 20)].status == "available"


def test_a_chip_with_several_uses_in_a_window_stays_held_until_all_are_used():
    slots = build_slots([_c(chip("bboost", 1, 19, number=2))], [UsedChip("bboost", 3)], GW)
    assert slots[0].status == "available" and slots[0].remaining == 1


def test_using_a_chip_in_the_first_window_leaves_the_second_window_available():
    slots = build_slots(
        [_c(chip("wildcard", 1, 19)), _c(chip("wildcard", 20, 38))],
        [UsedChip("wildcard", 5)],
        GW,
    )

    assert [(slot.status, slot.remaining, slot.used_event) for slot in slots] == [
        ("used", 0, 5),
        ("upcoming", 1, None),
    ]


def _c(d):
    from fpl_agent.rules import Chip

    return Chip(d["name"], d["number"], d["start_event"], d["stop_event"])


def test_unsupported_chips_are_shown_and_flagged():
    s = snap_with(chips=[chip("manager", 10, 30), chip("bboost", 1, 38)])
    report = advise(s, team(), [])
    slot = next(x for x in report.slots if x.name == "manager")
    assert slot.supported is False
    assert slot.label == "Manager"
    assert by_name(report)["manager"].action == "unsupported"
    assert any("Manager" in w and "not supported" in w for w in report.warnings)


# ---- the expiry warning ---------------------------------------------------------------------


def test_warns_when_a_held_chip_is_about_to_expire():
    s = snap_with(chips=[chip("bboost", 1, GW + 2), chip("wildcard", 1, 38)])
    warns = advise(s, team(), []).warnings
    assert any("Bench Boost" in w and f"Gameweek {GW + 2}" in w and "unused" in w for w in warns)
    assert not any("Wildcard" in w for w in warns)


def test_no_expiry_warning_for_a_used_chip_or_a_far_window():
    s = snap_with(chips=[chip("bboost", 1, GW + 2), chip("3xc", 1, GW + 20)])
    warns = advise(s, team(), [UsedChip("bboost", 3)]).warnings
    assert warns == ()


# ---- recommendations ------------------------------------------------------------------------


def test_bench_boost_played_in_a_double_gameweek_and_held_in_a_normal_one():
    rules = ChipRules(bench_boost_min_points=20.0)
    normal = advise(snap_with(), team(), [], rules)
    assert by_name(normal)["bboost"].action == "hold"
    double = advise(snap_with(fix=fixtures(doubles=ALL_DOUBLE)), team(), [], rules)
    a = by_name(double)["bboost"]
    assert a.action == "play" and double.recommended.name == "bboost" and "double" in a.reason


def test_bench_boost_held_when_a_better_gameweek_is_ahead():
    rules = ChipRules(bench_boost_min_points=10.0)
    later = {t: [GW + 2] for t in (1, 3, 5, 7)}
    a = by_name(advise(snap_with(fix=fixtures(doubles=later)), team(), [], rules))["bboost"]
    assert a.action == "hold" and f"Gameweek {GW + 2}" in a.reason


def test_triple_captain_needs_a_premium_double():
    rules = ChipRules(triple_captain_min_points=6.0)
    assert by_name(advise(snap_with(), team(), [], rules))["3xc"].action == "hold"
    only_tc = [chip("3xc", 1, 38)]
    double = advise(snap_with(fix=fixtures(doubles=ALL_DOUBLE), chips=only_tc), team(), [], rules)
    assert by_name(double)["3xc"].action == "play"


def test_free_hit_for_a_blank_gameweek_that_empties_the_squad():
    blank = fixtures(blanks={1: [GW], 3: [GW]})  # clubs 1-4 have no match
    report = advise(snap_with(fix=blank), team(), [])
    a = by_name(report)["freehit"]
    assert a.action == "play" and "no match" in a.reason
    assert by_name(advise(snap_with(), team(), []))["freehit"].action == "hold"


def test_wildcard_when_squad_health_is_poor():
    players = owned_players(universe())
    for p in players:
        if p["id"] in (10, 20, 31, 41):
            p.update(status="i", chance_of_playing_next_round=0)
    a = by_name(advise(snap_with(players), team(), []))["wildcard"]
    assert a.action == "play" and "4 of your players" in a.reason
    assert by_name(advise(snap_with(), team(), []))["wildcard"].action == "hold"


def test_only_one_chip_is_recommended_per_gameweek():
    players = owned_players(universe())
    for p in players:
        if p["id"] in (10, 20, 31, 41):
            p.update(status="i", chance_of_playing_next_round=0)
    blank = fixtures(blanks={1: [GW], 3: [GW]})
    report = advise(snap_with(players, blank), team(), [])
    plays = [a for a in report.advice if a.action == "play"]
    assert [a.name for a in plays] == ["freehit"] == [report.recommended.name]
    assert "one chip" in by_name(report)["wildcard"].reason


def test_a_used_chip_is_never_recommended():
    players = owned_players(universe())
    for p in players:
        if p["id"] in (10, 20, 31, 41):
            p.update(status="i", chance_of_playing_next_round=0)
    report = advise(snap_with(players), team(), [UsedChip("wildcard", 3)])
    assert "wildcard" not in by_name(report)


def test_a_wildcard_active_on_fpl_this_gameweek_is_not_offered_again():
    from fpl_agent.applier import SignedInTeam, cross_check_used_chips

    players = owned_players(universe())
    for p in players:
        if p["id"] in (10, 20, 31, 41):
            p.update(status="i", chance_of_playing_next_round=0)
    active = {"name": "wildcard", "status_for_entry": "active", "played_by_entry": [GW],
              "chip_type": "transfer", "is_pending": False}  # fmt: skip
    # Public history lists the Wildcard only after the Deadline.
    used = cross_check_used_chips(SignedInTeam(789, {"chips": [active]}), [])
    assert used is not None

    report = advise(snap_with(players), team(), used)

    assert "wildcard" not in by_name(report)
    assert report.recommended is None or report.recommended.name != "wildcard"


def test_a_chip_on_its_last_window_gameweek_is_played_rather_than_lost():
    s = snap_with(chips=[chip("bboost", 1, GW)])
    a = by_name(advise(s, team(), []))["bboost"]
    assert a.action == "play" and "expires" in a.reason


def test_numbers_in_reasons_come_from_the_projection():
    a = by_name(
        advise(
            snap_with(fix=fixtures(doubles=ALL_DOUBLE)),
            team(),
            [],
            ChipRules(bench_boost_min_points=20.0),
        )
    )["bboost"]
    assert a.value is not None and f"{a.value:.1f}" in a.reason


def test_schedule_covers_both_windows_and_excludes_a_used_chip_window():
    windows = [
        chip(name, start, stop)
        for name in ("wildcard", "freehit", "bboost", "3xc")
        for start, stop in ((GW - 1, GW + 3), (GW + 4, GW + 7))
    ]
    snap = snap_with(chips=windows)
    report = advise(snap, team(), [UsedChip("wildcard", GW)])
    assert len(report.schedule) == 7
    assert {entry.name for entry in report.schedule} == {"wildcard", "freehit", "bboost", "3xc"}
    assert all(entry.gameweek >= GW for entry in report.schedule)
    assert len({entry.gameweek for entry in report.schedule}) == len(report.schedule)
    assert next(e for e in report.schedule if e.name == "wildcard").window_start == GW + 4
    assert_schedule_grounding(report, snap)


def test_lower_priority_chip_moves_to_its_next_best_week_for_a_clash():
    snap = snap_with(chips=[chip("freehit", GW + 1, GW + 3), chip("wildcard", GW + 1, GW + 3)])
    report = advise(snap, team(), [])
    freehit = next(entry for entry in report.schedule if entry.name == "freehit")
    wildcard = next(entry for entry in report.schedule if entry.name == "wildcard")
    assert freehit.gameweek == GW + 1
    assert wildcard.gameweek == GW + 2
    assert wildcard.moved_for_clash
    assert f"Moved from Gameweek {GW + 1}" in wildcard.reason
    assert len({entry.gameweek for entry in report.schedule}) == len(report.schedule)
    assert_schedule_grounding(report, snap)


def test_schedule_marks_closing_window_and_keeps_chips_without_a_good_week():
    snap = snap_with(chips=[chip("bboost", GW, GW), chip("wildcard", GW, GW + 3)])
    report = advise(
        snap,
        team(),
        [],
        ChipRules(bench_boost_min_points=1_000),
    )
    boost = next(e for e in report.schedule if e.name == "bboost")
    assert boost.gameweek == GW and boost.use_it_or_lose_it
    assert boost.value is not None
    assert "expires" in boost.reason
    assert report.verdict.action == "use it or lose it"
    assert_schedule_grounding(report, snap)


def test_verdict_matches_scheduled_chip_for_this_gameweek():
    report = advise(
        snap_with(chips=[chip("bboost", GW, GW + 3)]),
        team(),
        [],
        ChipRules(bench_boost_min_points=1.0, expiry_warning_gws=0),
    )
    assert report.verdict.action == "play now"
    assert report.recommended.name == "bboost"


# ---- seams and guards -----------------------------------------------------------------------


def test_used_chips_are_read_from_the_team_file(tmp_path):
    path = tmp_path / "team.json"
    path.write_text(json.dumps({"chips_used": [{"name": "wildcard", "event": 5}]}))
    assert load_used_chips(path) == [UsedChip("wildcard", 5)]
    path.write_text(json.dumps({}))
    assert load_used_chips(path) is None
    path.write_text(json.dumps({"chips_used": [{"name": "wildcard"}]}))
    assert load_used_chips(path) is None


def test_missing_chip_history_disables_chip_recommendations():
    report = advise(snap_with(chips=[chip("bboost", 1, 38)]), team(), None)

    assert report.slots == ()
    assert report.recommended is None
    assert report.warnings == ("Chip history unavailable: sign in to check",)


def test_rules_are_replaceable():
    assert replace(ChipRules(), expiry_warning_gws=1).expiry_warning_gws == 1
    assert player and OWNED_IDS


def test_zero_value_wildcard_schedule_does_not_recommend_playing_now():
    snap = replace(snap_with(chips=[chip("wildcard", GW, GW + 5)]), gameweek=GW + 1)

    report = advise(snap, team(), [])

    wildcard = next(entry for entry in report.schedule if entry.name == "wildcard")
    assert wildcard.gameweek == snap.gameweek
    assert wildcard.value == 0.0
    assert report.verdict.action == "hold"
    assert "0.0" in report.verdict.reason
    assert "Play now" not in report.verdict.reason
