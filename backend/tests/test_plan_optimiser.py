import time
from collections import Counter

import pytest

from fpl_agent.plan import LocksClashError, OwnedPlayer, PlanRules, Team, make_plan, project
from plan_helpers import (
    DEF,
    FWD,
    GW,
    MID,
    OWNED_IDS,
    fixtures,
    owned_players,
    player,
    snapshot,
    team,
    universe,
)


def league(*extra):
    return owned_players(universe()) + list(extra)


def plan(extra=(), *, tm=None, rules=None, fix=None, players=None, chip=None):
    players = players if players is not None else league(*extra)
    snap = snapshot(players, fix)
    return make_plan(snap, tm or team(), rules or PlanRules(), chip=chip), players


def assert_valid(p, players):
    by = {x["id"]: x for x in players}
    squad = list(p.starting_xi) + list(p.bench)
    assert len(squad) == 15 == len(set(squad))
    assert Counter(by[i]["element_type"] for i in squad) == {1: 2, 2: 5, 3: 5, 4: 3}
    assert max(Counter(by[i]["team"] for i in squad).values()) <= 3
    xi = Counter(by[i]["element_type"] for i in p.starting_xi)
    assert len(p.starting_xi) == 11 and xi[1] == 1 and xi[2] >= 3 and xi[3] >= 2 and xi[4] >= 1
    assert by[p.bench[0]]["element_type"] == 1 and len(p.bench) == 4
    assert p.captain in p.starting_xi and p.vice_captain in p.starting_xi
    assert p.captain != p.vice_captain
    cost = sum(by[i]["now_cost"] for i in squad)
    assert cost <= 1000


def test_same_snapshot_and_rules_give_the_same_plan():
    star = player(900, 6, MID, ppg=7.0)
    a, _ = plan([star])
    b, _ = plan([star])
    assert a == b


def test_plan_is_a_valid_squad_xi_and_bench():
    p, players = plan()
    assert_valid(p, players)
    assert p.gameweek == GW and p.horizon == 5


def test_sample_team_is_valid_against_the_recorded_snapshot_rules():
    """The team shared by workflow, review, and browser fixtures fits its recorded GW rules."""
    from collections import Counter

    from plan_helpers import OWNED_IDS

    snap = snapshot(owned_players(universe()))
    by_id = {p["id"]: p for p in snap.bootstrap["elements"]}
    squad = [by_id[player_id] for player_id in OWNED_IDS]
    settings = snap.bootstrap["game_settings"]
    positions = Counter(p["element_type"] for p in squad)
    assert len(squad) == settings["squad_squadsize"] == 15
    assert positions == {1: 2, 2: 5, 3: 5, 4: 3}
    assert max(Counter(p["team"] for p in squad).values()) <= settings["squad_team_limit"]
    assert sum(p["now_cost"] for p in squad) <= settings["squad_total_spend"]


def test_no_transfer_banks_the_free_transfer():
    p, _ = plan()
    assert p.transfers == () and p.hits == 0 and p.hit_cost == 0
    assert p.banking == "roll" and p.free_transfers_used == 0
    assert p.free_transfers_next == 2
    assert p.net_gain == 0.0


def test_banking_is_capped_by_the_season_rule_from_the_api():
    p, _ = plan(tm=team(free_transfers=5))  # game_settings.max_extra_free_transfers is 4
    assert p.free_transfers_next == 5


def test_free_transfer_used_for_a_clear_upgrade_with_prices_and_points_difference():
    star = player(900, 6, MID, ppg=7.0)
    p, players = plan([star])
    assert_valid(p, players)
    (t,) = p.transfers
    assert t.in_id == 900 and t.buy_price == 60 and t.sell_price == 60
    assert t.out_id in OWNED_IDS and t.out_name == f"P{t.out_id}"
    assert t.points_diff > 5
    assert p.banking == "use" and p.free_transfers_used == 1 and p.free_transfers_next == 1
    assert p.hits == 0 and p.net_gain == pytest.approx(p.projected_points - p.keep_points)
    assert p.net_gain > 5 and p.bank_after == 0


def test_marginal_upgrade_is_not_worth_a_free_transfer():
    p, _ = plan([player(900, 6, MID, ppg=4.1)])
    assert p.transfers == ()


def test_hit_not_proposed_when_gain_is_below_cost_plus_margin():
    # two upgrades worth about 5 points each: a Hit would need 4 + 3
    p, _ = plan([player(900, 6, MID, ppg=5.5), player(901, 7, DEF, ppg=5.5)])
    assert len(p.transfers) == 1 and p.hits == 0 and p.hit_cost == 0


def test_hit_proposed_when_gain_beats_cost_by_the_margin():
    p, _ = plan([player(900, 6, MID, ppg=7.0), player(901, 7, DEF, ppg=7.0)])
    assert len(p.transfers) == 2 and p.hits == 1 and p.hit_cost == 4
    assert p.free_transfers_used == 1 and p.free_transfers_next == 1
    assert p.net_gain == pytest.approx(p.projected_points - p.keep_points - 4)


@pytest.mark.parametrize("chip", ["wildcard", "freehit", "bboost", "3xc"])
def test_chip_plan_uses_chip_scoring_and_applies_hit_rules(chip):
    extras = [player(900, 6, MID, ppg=8.0), player(901, 7, DEF, ppg=8.0)]
    rules = PlanRules(horizon=1)
    p, players = plan(extras, rules=rules, chip=chip)
    snap = snapshot(players)
    projection = project(snap, horizon=1)
    gw = p.gameweek
    expected = sum(projection[i].by_gameweek[gw] for i in p.starting_xi)
    expected += projection[p.captain].by_gameweek[gw]
    if chip == "bboost":
        expected += sum(projection[i].by_gameweek[gw] for i in p.bench)
    if chip == "3xc":
        expected += projection[p.captain].by_gameweek[gw]
        assert p.captain == max(p.starting_xi, key=lambda i: projection[i].by_gameweek[gw])
    assert p.projected_points == pytest.approx(expected)
    if chip in {"wildcard", "freehit"}:
        assert p.hit_cost == 0
    else:
        assert p.hit_cost == p.hits * rules.hit_cost
    if chip in {"wildcard", "freehit"}:
        assert p.hits == 0
        assert p.free_transfers_used == 0
        assert p.free_transfers_next == 2


def test_hit_margin_is_configurable():
    extra = [player(900, 6, MID, ppg=7.0), player(901, 7, DEF, ppg=7.0)]
    p, _ = plan(extra, rules=PlanRules(hit_margin=50.0))
    assert len(p.transfers) == 1


def test_at_most_one_hit_by_default_and_none_when_disallowed():
    extra = [player(900 + i, 6 + i % 3, MID if i % 2 else DEF, ppg=8.0) for i in range(4)]
    p, _ = plan(extra)
    assert p.hits == 1 and len(p.transfers) == 2
    p0, _ = plan(extra, rules=PlanRules(max_hits=0))
    assert p0.hits == 0 and len(p0.transfers) == 1
    p2, _ = plan(extra, rules=PlanRules(max_hits=2))
    assert p2.hits == 2 and p2.hit_cost == 8


def test_two_free_transfers_cover_two_upgrades_without_a_hit():
    p, _ = plan(
        [player(900, 6, MID, ppg=5.5), player(901, 7, DEF, ppg=5.5)], tm=team(free_transfers=2)
    )
    assert len(p.transfers) == 2 and p.hits == 0


def test_budget_edge_selling_price_plus_bank_exactly_affordable():
    # sell P67 (selling price 60) and bank 5: a 65 forward is affordable, a 66 one is not
    tm = Team(
        tuple(
            OwnedPlayer(o.player_id, 60 if o.player_id in (67, 77, 87) else o.selling_price)
            for o in team().players
        ),
        5,
        1,
    )
    ok, _ = plan([player(900, 8, FWD, ppg=9.0, cost=65)], tm=tm)
    assert [t.in_id for t in ok.transfers] == [900] and ok.bank_after == 0
    no, _ = plan([player(900, 8, FWD, ppg=9.0, cost=66)], tm=tm)
    assert all(t.in_id != 900 for t in no.transfers)


def test_club_limit_forces_selling_a_player_from_that_club():
    # club 1 already has 3 (ids 10, 11, 14); the star from club 1 needs one of them out
    p, players = plan([player(900, 1, MID, ppg=9.0)])
    assert_valid(p, players)
    (t,) = p.transfers
    assert t.in_id == 900 and t.out_id in (10, 11, 14)


def test_double_gameweek_player_is_captain():
    fx = fixtures(doubles={3: [GW]})
    p, _ = plan(fix=fx)
    assert p.captain in (31, 34)


def test_blank_gameweek_squad_still_fields_the_best_available_xi():
    fx = fixtures(blanks={1: [GW], 2: [GW]})
    p, players = plan(fix=fx)
    assert_valid(p, players)
    assert not {10, 11, 14, 20, 21, 24} & set(p.starting_xi) or len(p.starting_xi) == 11


def test_injured_player_is_not_started_and_is_replaced():
    players = league(player(900, 6, MID, ppg=4.0))
    for pl in players:
        if pl["id"] == 34:
            pl.update(status="i", chance_of_playing_next_round=0)
    p, _ = plan(players=players)
    assert 34 not in p.starting_xi
    assert 34 in {t.out_id for t in p.transfers} or 34 in p.bench


def test_lock_on_unowned_player_buys_him():
    p, _ = plan(rules=PlanRules(locks=frozenset({70})))
    assert 70 in {t.in_id for t in p.transfers}


def test_lock_on_owned_player_means_never_sell():
    players = league(player(900, 6, MID, ppg=9.0))
    for pl in players:
        if pl["id"] == 34:
            pl.update(form="0.0", points_per_game="0.0")
    free, _ = plan(players=players)
    assert 34 in {t.out_id for t in free.transfers}
    kept, _ = plan(players=players, rules=PlanRules(locks=frozenset({34})))
    assert 34 not in {t.out_id for t in kept.transfers}


def test_ban_on_owned_player_sells_him():
    p, _ = plan(rules=PlanRules(bans=frozenset({34})))
    assert 34 in {t.out_id for t in p.transfers}
    assert 34 not in p.starting_xi + p.bench


def test_ban_on_unowned_player_keeps_him_out():
    p, _ = plan([player(900, 6, MID, ppg=9.0)], rules=PlanRules(bans=frozenset({900})))
    assert 900 not in {t.in_id for t in p.transfers}


def test_lock_and_ban_on_same_player_name_the_clash():
    with pytest.raises(LocksClashError) as e:
        plan(rules=PlanRules(locks=frozenset({34}), bans=frozenset({34})))
    assert sorted(e.value.clashing) == ["Ban P34", "Lock P34"]


def test_locks_needing_more_hits_than_allowed_name_which_clash():
    # three unowned forwards locked with one free transfer and one Hit allowed
    locks = frozenset({68, 78, 88})
    with pytest.raises(LocksClashError) as e:
        plan(rules=PlanRules(locks=locks | frozenset({10})))  # P10 is owned: no clash of his own
    assert sorted(e.value.clashing) == ["Lock P68", "Lock P78", "Lock P88"]


def test_locking_too_many_from_one_club_names_them():
    locks = frozenset({10, 11, 14, 12})  # four from club 1; club limit is 3
    with pytest.raises(LocksClashError) as e:
        plan(rules=PlanRules(locks=locks))
    assert set(e.value.clashing) == {"Lock P10", "Lock P11", "Lock P14", "Lock P12"}


def test_lock_that_ends_up_on_the_bench_warns():
    players = league()
    for pl in players:
        if pl["id"] == 70:
            pl.update(form="0.5", points_per_game="0.5")
    p, _ = plan(players=players, rules=PlanRules(locks=frozenset({70})))
    assert 70 in p.bench
    assert any("P70" in w and "bench" in w.lower() for w in p.warnings)


def test_no_warning_when_locked_player_starts():
    p, _ = plan(rules=PlanRules(locks=frozenset({34})))
    assert not any("bench" in w.lower() for w in p.warnings)


def test_formation_bounds_are_respected():
    p, players = plan(rules=PlanRules(formation={FWD: (3, 3)}))
    by = {x["id"]: x for x in players}
    assert sum(by[i]["element_type"] == FWD for i in p.starting_xi) == 3


def test_full_league_run_is_fast():
    players = []
    for t in range(1, 21):
        for i, pos in enumerate([1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 4, 4, 4, 4]):
            players.append(
                player(
                    t * 100 + i,
                    t,
                    pos,
                    ppg=1.0 + (t * 7 + i * 3) % 9 * 0.7,
                    cost=40 + (t + i * 3) % 25,
                )
            )
    owned = []
    seen = Counter()
    limits = {1: 2, 2: 5, 3: 5, 4: 3}
    clubs = Counter()
    for pl in sorted(players, key=lambda x: x["now_cost"]):
        if seen[pl["element_type"]] < limits[pl["element_type"]] and clubs[pl["team"]] < 3:
            seen[pl["element_type"]] += 1
            clubs[pl["team"]] += 1
            owned.append(OwnedPlayer(pl["id"], pl["now_cost"]))
    tm = Team(tuple(owned), 100, 2)
    start = time.perf_counter()
    p = make_plan(snapshot(players, fixtures(clubs=20)), tm, PlanRules())
    assert time.perf_counter() - start < 20
    assert_valid(p, players)


def test_cli_prints_the_plan_from_the_stored_snapshot(tmp_path, capsys):
    import json

    from fpl_agent.cli import main
    from fpl_agent.snapshot import SnapshotStore

    SnapshotStore(tmp_path).save(snapshot(league(player(900, 6, MID, ppg=7.0))))
    tfile = tmp_path / "team.json"
    tfile.write_text(
        json.dumps(
            {
                "bank": 0,
                "free_transfers": 1,
                "players": [
                    {"id": o.player_id, "selling_price": o.selling_price} for o in team().players
                ],
            }
        )
    )
    assert main(["--data-dir", str(tmp_path), "plan", "--team", str(tfile)]) == 0
    out = capsys.readouterr().out
    assert "P900 in (6.0m)" in out and "captain" in out
    assert (
        main(
            [
                "--data-dir",
                str(tmp_path),
                "plan",
                "--team",
                str(tfile),
                "--lock",
                "34",
                "--ban",
                "34",
            ]
        )
        == 1
    )


def test_unknown_player_in_locks_is_refused():
    with pytest.raises(ValueError, match="not in the Snapshot"):
        plan(rules=PlanRules(locks=frozenset({5})))


# ---- evidence margin: a Hit must clear more when the projection rests on few matches ---------


def finished_snapshot(players, finished):
    snap = snapshot(players)
    for e in snap.bootstrap["events"]:
        e["finished"] = e["id"] <= finished
    return snap


def evidence_plan(extra, *, finished, rules):
    players = league(*extra)
    return make_plan(finished_snapshot(players, finished), team(), rules)


# two upgrades: the second clears a Hit's 4 + 3 but not the 5 more asked after one Gameweek
HIT_PAIR = [player(900, 6, MID, ppg=6.5), player(901, 7, DEF, ppg=6.5)]


def test_early_hit_must_clear_the_evidence_margin():
    rules = PlanRules(hit_evidence_margin=6.0)
    early = evidence_plan(HIT_PAIR, finished=1, rules=rules)
    assert early.hits == 0 and len(early.transfers) == 1
    assert early.evidence_margin == pytest.approx(6.0 * 5 / 6)


def test_the_same_hit_clears_once_matches_have_been_played():
    rules = PlanRules(hit_evidence_margin=6.0)
    late = evidence_plan(HIT_PAIR, finished=30, rules=rules)
    assert late.hits == 1 and late.hit_cost == 4
    assert late.evidence_margin == pytest.approx(6.0 * 5 / 35)


def test_without_an_evidence_margin_the_early_hit_is_taken():
    plain = evidence_plan(HIT_PAIR, finished=1, rules=PlanRules())
    assert plain.hits == 1 and plain.evidence_margin == 0.0


def test_a_hit_that_clears_the_raised_margin_says_so_in_its_reason():
    from fpl_agent.plan.cli import render

    big = [player(900, 6, MID, ppg=9.0), player(901, 7, DEF, ppg=9.0)]
    p = evidence_plan(big, finished=1, rules=PlanRules(hit_evidence_margin=6.0))
    assert p.hits == 1
    line = next(x for x in render(p).splitlines() if x.strip().startswith("Hit:"))
    assert "margin 3.0" in line and "5.0 more" in line and "1 Gameweek" in line


def test_explicit_max_hits_still_wins_over_the_evidence_margin():
    big = [player(900, 6, MID, ppg=9.0), player(901, 7, DEF, ppg=9.0)]
    rules = PlanRules(hit_evidence_margin=6.0, max_hits=0)
    assert evidence_plan(big, finished=1, rules=rules).hits == 0


# ---- only accepted players can be bought (#196, spec R6, A3, A4) ----------------------------


def accepted_only(**kw):
    return PlanRules(buy_only_accepted=True, **kw)


def test_with_nobody_accepted_there_are_no_transfers_and_the_free_transfer_rolls():
    star = player(900, 6, MID, ppg=7.0)
    p, _ = plan([star], rules=accepted_only())
    assert p.transfers == () and p.hits == 0
    assert p.banking == "roll" and p.free_transfers_used == 0 and p.free_transfers_next == 2


def test_an_accepted_player_can_be_bought():
    star = player(900, 6, MID, ppg=7.0)
    p, _ = plan([star], rules=accepted_only(accepted=frozenset({900})))
    assert [t.in_id for t in p.transfers] == [900]


def test_a_super_liked_player_can_be_bought():
    star = player(900, 6, MID, ppg=7.0)
    p, _ = plan([star], rules=accepted_only(locks=frozenset({900})))
    assert [t.in_id for t in p.transfers] == [900]


def test_skipped_and_rejected_players_are_never_bought_outside_a_chip():
    stars = [player(900, 6, MID, ppg=7.0), player(901, 7, DEF, ppg=7.0)]
    p, _ = plan(stars, rules=accepted_only(bans=frozenset({901})))
    assert p.transfers == ()  # 900 is skipped (not accepted), 901 is rejected


def test_a_better_unaccepted_player_does_not_replace_the_accepted_one():
    stars = [player(900, 6, MID, ppg=6.0), player(901, 6, MID, ppg=9.0)]
    p, _ = plan(stars, rules=accepted_only(accepted=frozenset({900})))
    assert [t.in_id for t in p.transfers] == [900]


def test_the_hit_policy_still_applies_to_accepted_players():
    stars = [player(900, 6, MID, ppg=5.5), player(901, 7, DEF, ppg=5.5)]
    p, _ = plan(stars, rules=accepted_only(accepted=frozenset({900, 901})))
    assert len(p.transfers) == 1 and p.hits == 0  # a second move is a Hit not worth it


@pytest.mark.parametrize("chip", ["wildcard", "freehit"])
def test_wildcard_and_free_hit_may_buy_from_the_whole_pool(chip):
    stars = [player(900, 6, MID, ppg=8.0), player(901, 7, DEF, ppg=8.0)]
    p, _ = plan(stars, rules=accepted_only(horizon=1), chip=chip)
    assert {900, 901} <= {t.in_id for t in p.transfers}


def test_a_chip_plan_still_prefers_an_accepted_card_when_the_choice_is_level():
    twins = [player(900 + i, 5 + i, FWD, ppg=8.0) for i in range(4)]  # three forward slots
    rules = accepted_only(horizon=1, accepted=frozenset({903}))
    p, _ = plan(twins, rules=rules, chip="wildcard")
    assert 903 in {t.in_id for t in p.transfers}


def test_other_chips_keep_the_restriction():
    star = player(900, 6, MID, ppg=8.0)
    p, _ = plan([star], rules=accepted_only(horizon=1), chip="bboost")
    assert p.transfers == ()


def test_a_forced_sale_with_no_accepted_cover_buys_only_the_replacement_and_says_so():
    stars = [player(900, 6, MID, ppg=7.0), player(901, 7, DEF, ppg=7.0)]
    banned = next(i for i in OWNED_IDS if i >= 10 and snapshot_position(i) == DEF)
    p, _ = plan(stars, rules=accepted_only(bans=frozenset({banned})))
    assert len(p.transfers) == 1 and p.transfers[0].out_id == banned
    assert any("no accepted player could" in w for w in p.warnings)


def snapshot_position(pid):
    return next(x["element_type"] for x in league() if x["id"] == pid)
