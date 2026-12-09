from fpl_agent.retro import compare_gameweek


def test_comparison_attributes_actual_points_and_bench_captain_hit_and_chip():
    result = compare_gameweek(
        gameweek=14,
        live={
            "elements": [
                {"id": 1, "stats": {"total_points": 6}},
                {"id": 2, "stats": {"total_points": 9}},
                {"id": 3, "stats": {"total_points": 8}},
            ]
        },
        picks={
            "entry_history": {
                "points": 15,
                "event_transfers_cost": 4,
                "points_on_bench": 4,
                "active_chip": "bboost",
            },
            "picks": [
                {"element": 1, "multiplier": 2, "is_captain": True, "position": 1},
                {"element": 2, "multiplier": 1, "is_captain": False, "position": 12},
                {"element": 3, "multiplier": 1, "is_captain": False, "position": 2},
            ],
        },
        plan={"projected_points": 18, "captain": 2, "bench": [2]},
        recommended=None,
        final_points=15,
    )
    assert result["actual_points"] == 15
    assert result["projected_points"] == 18
    assert result["captain"] == {"chosen": 1, "best": 3, "points_lost": 2}
    assert result["bench_points"] == 9
    assert result["hit"] == {"cost": 4, "gain": 0}
    assert result["chip"] == {
        "name": "bboost",
        "points": 9,
        "team_points": 15,
        "vs_projection": -3,
    }
    assert result["attribution"]


def test_retro_compares_approved_transfers_and_captain_to_actual_choices():
    from fpl_agent.retro import _decision_comparison

    result = _decision_comparison(
        {"captain": 10, "transfers": [[1, 2]]},
        11,
        [{"element_out": 1, "element_in": 3}],
    )
    assert result["captain"]["changed"] is True
    assert result["transfers"]["changed"] is True
    assert result["changed"] is True
