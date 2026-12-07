"""No-transfer baseline scores from fixed, final FPL data (#158)."""

from dataclasses import replace

import pytest

from fpl_agent.retro_baseline import (
    ComparisonUnavailable,
    PlanChoices,
    baseline_report,
    compare_with_baseline,
    plan_choices,
)
from plan_helpers import player, snapshot

# Players 1-15 are the pre-Run squad: a 3-4-3 XI (1-11), then the reserve goalkeeper first on
# the bench. 16 is a forward the Plan buys for 11; 17 a midfielder it may buy for 15.
POSITIONS = [1, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 1, 2, 2, 3, 4, 3]
PLAN = PlanChoices(
    transfers=((11, 16),),
    starting_xi=(*range(1, 11), 16),
    bench=(12, 13, 14, 15),
    captain=5,
    vice_captain=6,
    chip=None,
)


@pytest.fixture
def gameweek():
    boot = snapshot([player(i, (i - 1) // 3 + 1, pos) for i, pos in enumerate(POSITIONS, 1)])
    return {
        "bootstrap": boot.bootstrap,
        "live": {
            "elements": [
                {"id": i, "stats": {"total_points": 10 if i == 16 else 2, "minutes": 90}}
                for i in range(1, 18)
            ]
        },
        "pre_run_team": {
            "player_ids": list(range(1, 16)),
            "free_transfers": 0,
            "transfers_made": 0,
            "hit_points_per_transfer": 4,
        },
        "plan": PLAN,
    }


def stats(gameweek):
    return {p["id"]: p["stats"] for p in gameweek["live"]["elements"]}


def scores(result):
    return result.plan_net_points, result.baseline_net_points, result.delta


def test_a_transfer_with_a_hit_deducts_the_hit_from_the_plan_only(gameweek):
    result = compare_with_baseline(**gameweek)

    # Plan: ten players on 2, the new forward on 10, captain doubled, minus a 4-point hit.
    assert scores(result) == (28, 24, 4)
    assert (result.plan_hit_cost, result.baseline_hit_cost) == (4, 0)


def test_hits_already_taken_before_the_run_count_against_both_teams(gameweek):
    gameweek["pre_run_team"].update(free_transfers=1, transfers_made=2)

    result = compare_with_baseline(**gameweek)

    assert (result.plan_hit_cost, result.baseline_hit_cost) == (8, 4)
    assert scores(result) == (24, 20, 4)


def test_a_bought_captain_and_bench_player_fall_back_to_the_players_sold_for_them(gameweek):
    gameweek["plan"] = replace(
        PLAN,
        transfers=((11, 16), (15, 17)),
        captain=16,
        bench=(12, 13, 14, 17),
    )
    stats(gameweek)[17]["total_points"] = 4

    result = compare_with_baseline(**gameweek)

    # Plan: 10 x 2 + 10 + captain 10 - 8. Baseline: 11 takes the armband, 15 the bench slot.
    assert scores(result) == (32, 24, 8)
    assert result.fallbacks == ((16, 11), (17, 15))


def test_autosubs_follow_bench_order_and_formation_and_the_vice_takes_the_armband(gameweek):
    gameweek["plan"] = replace(PLAN, bench=(12, 15, 13, 14))  # a midfielder comes on first
    live = stats(gameweek)
    for pid in (1, 2, 5, 16):  # goalkeeper, a defender, the captain and the new forward
        live[pid].update(minutes=0, total_points=0)
    for pid, points in {6: 3, 12: 5, 13: 7, 14: 11, 15: 9}.items():
        live[pid]["total_points"] = points

    result = compare_with_baseline(**gameweek)

    # Plan: all four come on (5 + 9 + 7 + 11), the vice's 3 doubled, minus the hit.
    # Baseline: the sold forward played, so the last defender (11 points) stays on the bench.
    assert scores(result) == (46, 41, 5)


def test_a_goalkeeper_is_only_replaced_by_the_reserve_goalkeeper(gameweek):
    live = stats(gameweek)
    live[1].update(minutes=0, total_points=0)
    live[12].update(minutes=0, total_points=0)
    live[13]["total_points"] = 9

    result = compare_with_baseline(**gameweek)

    assert scores(result) == (26, 22, 4)


def test_bench_boost_scores_both_benches_and_reports_the_plan_bench_points(gameweek):
    gameweek["plan"] = replace(PLAN, chip="bboost")
    stats(gameweek)[1].update(minutes=0, total_points=0)

    result = compare_with_baseline(**gameweek)

    assert scores(result) == (34, 30, 4)
    assert result.chip_points == 8


def test_triple_captain_reports_only_the_extra_captain_points(gameweek):
    gameweek["plan"] = replace(PLAN, chip="3xc", captain=16)
    live = stats(gameweek)
    live[16].update(minutes=0, total_points=0)  # the triple passes to the vice-captain
    live[6]["total_points"] = 5

    result = compare_with_baseline(**gameweek)

    assert scores(result) == (31, 29, 2)
    assert result.chip_points == 5


def test_wildcard_baseline_has_no_chip_and_the_savings_are_the_waived_hits(gameweek):
    gameweek["plan"] = replace(PLAN, chip="wildcard")
    gameweek["pre_run_team"]["transfers_made"] = 1  # one hit already taken this Gameweek

    result = compare_with_baseline(**gameweek)

    assert scores(result) == (32, 20, 12)
    assert (result.plan_hit_cost, result.baseline_hit_cost) == (0, 4)
    assert result.chip_points == 8


def test_free_hit_reports_the_points_versus_holding_the_pre_run_squad(gameweek):
    gameweek["plan"] = replace(PLAN, chip="freehit")

    result = compare_with_baseline(**gameweek)

    assert scores(result) == (32, 24, 8)
    assert result.chip_points == 8


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda g: g.update(pre_run_team=None), "pre-Run squad and transfer state"),
        (lambda g: g["pre_run_team"].pop("hit_points_per_transfer"), "pre-Run squad"),
        (lambda g: g.update(plan=None), "No Plan"),
        (lambda g: g.update(live={"elements": []}), "Final player points or minutes"),
        (lambda g: g["bootstrap"].update(element_types=[]), "squad and formation rules"),
        (lambda g: g["pre_run_team"].update(player_ids=list(range(2, 17))), "saved squad"),
        (lambda g: g.update(plan=replace(PLAN, captain=12)), "lineup"),
        (lambda g: g.update(plan=replace(PLAN, bench=(13, 12, 14, 15))), "bench order"),
        (lambda g: g.update(plan=replace(PLAN, chip="manager")), "Chip"),
    ],
)
def test_inputs_that_cannot_reproduce_a_legal_baseline_make_it_unavailable(
    gameweek, change, reason
):
    change(gameweek)

    with pytest.raises(ComparisonUnavailable, match=reason):
        compare_with_baseline(**gameweek)


RUN = {
    "plan": {
        "transfers": [{"out_id": 11, "in_id": 16}],
        "starting_xi": [*range(1, 11), 16],
        "bench": [12, 13, 14, 15],
        "captain": 5,
        "vice_captain": 6,
    },
    "chip_report": {"recommended": {"name": "3xc"}},
}


# ---- What the Retrospective shows ------------------------------------------------------------


def report(gameweek, *, fpl_result=None):
    """The report for the gameweek's Plan, recorded as the owner's Approval."""
    plan = gameweek["plan"]
    approval = {
        "transfers": [list(pair) for pair in plan.transfers],
        "starting_xi": list(plan.starting_xi),
        "bench": list(plan.bench),
        "captain": plan.captain,
        "vice_captain": plan.vice_captain,
        "chip": plan.chip,
    }
    return baseline_report(
        bootstrap=gameweek["bootstrap"],
        live=gameweek["live"],
        run={"pre_run_team": gameweek["pre_run_team"]},
        approval=approval,
        fpl_result=fpl_result,
    )


def test_an_unplayed_plan_is_a_replay_shown_with_both_totals_and_the_fallbacks(gameweek):
    doc = report(gameweek)

    assert doc == {
        "available": True,
        "plan": {"net_points": 28, "source": "replay", "hit_cost": 4, "chip": None},
        "baseline": {"net_points": 24, "source": "replay", "hit_cost": 0, "chip": None},
        "delta": 4,
        "result": "win",
        "chip_effect": None,
        "fallbacks": ["P11 replaces P16 in the starting XI."],
    }


def test_a_played_plan_uses_the_actual_fpl_result(gameweek):
    doc = report(gameweek, fpl_result=(20, 4))

    assert (doc["plan"]["source"], doc["plan"]["hit_cost"]) == ("fpl", 4)
    assert (doc["plan"]["net_points"], doc["delta"], doc["result"]) == (20, -4, "loss")


def test_a_chip_effect_is_reported_beside_the_delta_and_not_added_to_it(gameweek):
    gameweek["plan"] = replace(PLAN, chip="bboost")

    doc = report(gameweek)

    assert doc["delta"] == doc["plan"]["net_points"] - doc["baseline"]["net_points"] == 4
    assert doc["chip_effect"] == {"label": "Bench Boost bench points", "points": 8}
    assert doc["baseline"]["chip"] == "Bench Boost"


def test_a_transfer_chip_baseline_shows_no_chip(gameweek):
    gameweek["plan"] = replace(PLAN, chip="freehit")

    doc = report(gameweek)

    assert (doc["plan"]["chip"], doc["baseline"]["chip"]) == ("Free Hit", None)
    assert doc["chip_effect"] == {"label": "Free Hit points versus the hold team", "points": 8}


def test_the_fallback_names_the_role_the_sold_player_takes(gameweek):
    gameweek["plan"] = replace(
        PLAN, transfers=((11, 16), (15, 17)), captain=16, bench=(12, 13, 14, 17)
    )

    assert report(gameweek)["fallbacks"] == [
        "P11 replaces P16 as captain.",
        "P15 replaces P17 at bench position 4.",
    ]


def test_unavailable_comparison_says_why():
    doc = baseline_report(bootstrap={}, live={}, run=RUN, approval=None, fpl_result=None)

    assert doc == {
        "available": False,
        "reason": "The pre-Run squad and transfer state were not saved.",
    }


def test_an_approval_saved_without_its_bench_cannot_be_compared(gameweek):
    approval = {"transfers": [], "starting_xi": [], "captain": 5, "vice_captain": 6}

    doc = baseline_report(bootstrap={}, live={}, run=RUN, approval=approval, fpl_result=None)

    assert doc == {"available": False, "reason": "The approved Plan's lineup was not saved."}


# ---- Which Plan is compared ------------------------------------------------------------------


def test_the_recommended_plan_is_compared_with_its_recommended_chip():
    assert plan_choices(RUN, None) == replace(PLAN, chip="3xc")


def test_the_approved_plan_is_compared_when_the_owner_approved_one():
    approval = {
        "transfers": [[15, 17]],
        "starting_xi": list(range(1, 12)),
        "bench": [12, 13, 14, 17],
        "captain": 7,
        "vice_captain": 8,
        "chip": "bboost",
    }

    assert plan_choices(RUN, approval) == PlanChoices(
        ((15, 17),), tuple(range(1, 12)), (12, 13, 14, 17), 7, 8, "bboost"
    )


def test_without_a_plan_there_is_nothing_to_compare():
    assert plan_choices(None, None) is None
    with pytest.raises(ComparisonUnavailable, match="incomplete"):
        plan_choices({"plan": {"captain": 5}}, None)
