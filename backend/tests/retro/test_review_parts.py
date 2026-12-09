"""The Retrospective's "Your team" and "Club and position trends" parts (spec T1, T3)."""

from fpl_agent.retro_review import (
    check_notes,
    club_position_trends,
    code_notes,
    review_rows,
    team_review,
)
from fpl_agent.workflow.lessons import LessonEvidence

# Squad: 1 GK (Ann), 2 DEF (Bob), 3 MID (Cat). Candidates: 4 MID, 5 MID, 6 MID, 7 DEF.
ELEMENTS = [
    {"id": 1, "web_name": "Ann", "team": 1, "element_type": 1, "now_cost": 50},
    {"id": 2, "web_name": "Bob", "team": 1, "element_type": 2, "now_cost": 50},
    {"id": 3, "web_name": "Cat", "team": 1, "element_type": 3, "now_cost": 80},
    {"id": 4, "web_name": "Dan", "team": 2, "element_type": 3, "now_cost": 85},
    {"id": 5, "web_name": "Eve", "team": 2, "element_type": 3, "now_cost": 90, "status": "a"},
    {"id": 6, "web_name": "Fay", "team": 3, "element_type": 3, "now_cost": 75, "status": "i"},
    {"id": 7, "web_name": "Gus", "team": 3, "element_type": 2, "now_cost": 40},
]
BOOT = {"elements": ELEMENTS, "teams": [{"id": t, "name": f"Club{t}"} for t in (1, 2, 3)]}
PICKS = {
    "picks": [
        {"element": 1, "position": 1, "multiplier": 1, "is_captain": False},
        {"element": 2, "position": 2, "multiplier": 1, "is_captain": False},
        {"element": 3, "position": 12, "multiplier": 0, "is_captain": True},
    ]
}
LIVE = {
    pid: {"total_points": pts, "minutes": 90}
    for pid, pts in {1: 2, 2: 6, 3: 3, 4: 12, 5: 15, 6: 20, 7: 1}.items()
}


def review(**over):
    args = dict(
        gameweek=13,
        bootstrap=BOOT,
        deadline_bootstrap=BOOT,
        picks=PICKS,
        live=LIVE,
        transfers=[],
        projections={1: 3.0, 2: 4.0, 3: 6.0},
        pre_run_team={
            "bank": 5,
            "selling_prices": {"1": 50, "2": 50, "3": 80},
        },
        team_limit=3,
    )
    args.update(over)
    return team_review(**args)


def player(doc, pid):
    return next(p for p in doc["players"] if p["id"] == pid)


def test_each_player_shows_projected_and_actual_points_and_role():
    doc = review()

    cat = player(doc, 3)
    assert (cat["name"], cat["projected"], cat["actual"]) == ("Cat", 6.0, 3)
    assert cat["role"] == "bench"
    assert player(doc, 2)["role"] == "starter"
    assert player(doc, 3)["captain"] is True


def test_best_alternative_is_the_top_scorer_within_selling_price_plus_bank():
    # Cat sells for 8.0 and the bank is 0.5, so 8.5 is the limit: Dan (8.5) fits; Eve (9.0)
    # scored more but is too dear; Fay is injured at the Deadline.
    alternative = player(review(), 3)["alternative"]

    assert (alternative["id"], alternative["name"], alternative["actual"]) == (4, "Dan", 12)
    assert alternative["price"] == 8.5


def test_the_alternative_uses_prices_and_availability_at_the_deadline_not_after():
    later = {**BOOT, "elements": [{**e, "now_cost": 99} if e["id"] == 4 else e for e in ELEMENTS]}

    # Dan cost 8.5 at the Deadline and 9.9 after it: he was still affordable then.
    assert player(review(bootstrap=later), 3)["alternative"]["id"] == 4
    hurt = {**BOOT, "elements": [{**e, "status": "i"} if e["id"] == 4 else e for e in ELEMENTS]}
    assert player(review(deadline_bootstrap=hurt), 3)["alternative"] is None


def test_a_doubtful_player_below_75_percent_is_not_an_alternative():
    doubtful = {
        **BOOT,
        "elements": [
            {**e, "status": "d", "chance_of_playing_next_round": 50} if e["id"] == 4 else e
            for e in ELEMENTS
        ],
    }

    assert player(review(deadline_bootstrap=doubtful), 3)["alternative"] is None


def test_alternatives_leave_out_owned_players_and_a_fourth_club_player():
    owned_all = {
        **PICKS,
        "picks": [*PICKS["picks"], {"element": 4, "position": 13, "multiplier": 0}],
    }

    assert player(review(picks=owned_all), 3)["alternative"] is None
    crowded = {
        **BOOT,
        "elements": [{**e, "team": 2} if e["id"] in (1, 2) else e for e in ELEMENTS],
    }
    # Club 2 already has two squad players left after the sale; a third is fine, a fourth is not.
    assert player(review(deadline_bootstrap=crowded, team_limit=2), 3)["alternative"] is None


def test_without_a_saved_selling_price_the_alternative_is_unavailable():
    doc = review(pre_run_team=None)

    assert player(doc, 3)["alternative"] is None
    assert doc["alternatives_available"] is False


def test_transfers_show_the_player_in_against_the_player_out():
    doc = review(transfers=[{"element_in": 3, "element_out": 4}])

    assert doc["transfers"] == [
        {
            "cite": "transfer:4-3",
            "in": {"id": 3, "name": "Cat", "projected": 6.0, "actual": 3},
            "out": {"id": 4, "name": "Dan", "projected": None, "actual": 12},
            "difference": -9,
        }
    ]


def evidence(gw_rows):
    return {gw: [LessonEvidence(*row) for row in rows] for gw, rows in gw_rows.items()}


def test_trends_flag_owned_cold_groups_and_unowned_hot_groups():
    # Club1 MID (owned: Cat) is under projection in 4 of 5 Gameweeks; Club2 MID (not owned) is over
    # in 4 of 5. Club3 DEF is mixed.
    history = evidence(
        {
            gw: [
                (1, "Club1", 3, 10.0, 6 if gw != 9 else 12, 0.0),
                (2, "Club2", 3, 10.0, 15 if gw != 9 else 4, 0.0),
                (3, "Club3", 2, 10.0, 8 if gw % 2 else 12, 0.0),
            ]
            for gw in range(9, 14)
        }
    )

    trends = club_position_trends(
        gameweek=13,
        evidence=history,
        stats={},
        bootstrap=BOOT,
        owned={(1, 3), (1, 1), (1, 2)},
    )

    assert trends["gameweeks"] == [9, 10, 11, 12, 13]
    flagged = {g["cite"]: g["flag"] for g in trends["groups"] if g["flag"]}
    assert flagged == {"trend:1-3": "cold_owned", "trend:2-3": "hot_unowned"}
    cold = next(g for g in trends["groups"] if g["cite"] == "trend:1-3")
    assert (cold["club"], cold["position"]) == ("Club1", "MID")
    assert (cold["projected"], cold["actual"], cold["difference"]) == (50.0, 36, -14.0)


def test_trends_use_only_the_last_five_finished_gameweeks_up_to_this_one():
    history = evidence({gw: [(1, "Club1", 3, 10.0, 10, 0.0)] for gw in range(1, 16)})

    trends = club_position_trends(
        gameweek=13, evidence=history, stats={}, bootstrap=BOOT, owned=set()
    )

    assert trends["gameweeks"] == [9, 10, 11, 12, 13]


def test_trends_sum_goals_clean_sheets_and_xg_from_final_stats():
    history = evidence({13: [(1, "Club1", 2, 4.0, 6, 0.0)]})
    boot = {
        **BOOT,
        "elements": [*ELEMENTS, {"id": 8, "web_name": "Hal", "team": 1, "element_type": 2}],
    }
    stats = {
        13: {
            2: {"goals_scored": 1, "clean_sheets": 1, "expected_goals": "0.40"},
            8: {"goals_scored": 0, "clean_sheets": 1, "expected_goals": "0.10"},
        }
    }

    trends = club_position_trends(
        gameweek=13, evidence=history, stats=stats, bootstrap=boot, owned={(1, 2)}
    )

    group = trends["groups"][0]
    assert (group["goals"], group["clean_sheets"], group["xg"]) == (1, 1, 0.5)


def full_doc():
    doc = {"gameweek": 13, "team": review(), "captain": {}}
    doc.update(actual_points=40, projected_points=55.0, projection_delta=-15.0)
    doc["captain"] = {"chosen_name": "Cat", "best_name": "Bob", "points_lost": 3}
    doc["trends"] = club_position_trends(
        gameweek=13,
        evidence=evidence({gw: [(1, "Club1", 3, 10.0, 6, 0.0)] for gw in range(9, 14)}),
        stats={},
        bootstrap=BOOT,
        owned={(1, 3)},
    )
    return doc


def test_every_row_has_an_id_the_notes_can_cite():
    rows = review_rows(full_doc())

    ids = {row["id"] for row in rows}
    assert {"headline", "captain", "player:3", "trend:1-3"} <= ids
    assert len(ids) == len(rows)


def test_a_note_must_cite_a_row_from_the_parts():
    doc = full_doc()
    ok = {
        "went_well": [{"text": "Bob did well.", "cite": "player:2"}],
        "went_wrong": [],
        "improve": [],
    }
    uncited = {
        "went_well": [{"text": "Bob did well.", "cite": ""}],
        "went_wrong": [],
        "improve": [],
    }
    unknown = {"went_well": [], "went_wrong": [{"text": "x", "cite": "player:99"}], "improve": []}

    assert check_notes(ok, review_rows(doc)) == []
    assert check_notes(uncited, review_rows(doc))
    assert check_notes(unknown, review_rows(doc))
    assert check_notes({"went_well": [], "went_wrong": [], "improve": []}, review_rows(doc))


def test_code_notes_are_the_three_largest_findings_and_never_empty():
    doc = full_doc()
    notes = code_notes(review_rows(doc))
    items = [item for kind in ("went_well", "went_wrong", "improve") for item in notes[kind]]

    assert len(items) == 3
    assert all(item["cite"] and item["text"] for item in items)
    rows = {row["id"]: row for row in review_rows(doc)}
    sizes = sorted((row["size"] for row in rows.values()), reverse=True)
    assert sorted((rows[item["cite"]]["size"] for item in items), reverse=True) == sizes[:3]
    assert notes["source"] == "code"
