"""The Retrospective's "Cards and experts" part (spec T1, T4)."""

from fpl_agent.retro_cards import (
    card_outcomes,
    curation_comparison,
    expert_picks,
    expert_records,
)
from fpl_agent.retro_review import review_rows

POINTS = {4: 12, 5: 2, 6: 9, 7: 1, 8: 6, 9: 0, 10: 3}
CARDS = [
    {"player_id": 4, "name": "Dan", "team": "ARS", "position": 3, "category": "transfer"},
    {"player_id": 5, "name": "Eve", "team": "CHE", "position": 3, "category": "transfer"},
    {"player_id": 6, "name": "Fay", "team": "LIV", "position": 2, "category": "transfer"},
    {"player_id": 7, "name": "Gus", "team": "MCI", "position": 4, "category": "transfer"},
    {"player_id": 8, "name": "Hal", "team": "BOU", "position": 3, "category": "transfer"},
    {"player_id": 10, "name": "Ian", "team": "FUL", "position": 2, "category": "bench"},
]
SWIPES = [
    {"player_id": 4, "decision": "accept"},
    {"player_id": 5, "decision": "accept"},
    {"player_id": 6, "decision": "reject"},
    {"player_id": 7, "decision": "skip"},
    {"player_id": 8, "decision": "superlike"},
    {"player_id": 10, "decision": "start_pref"},
]


def outcomes(**over):
    args = dict(
        cards=CARDS,
        swipes=SWIPES,
        points=POINTS,
        projections={4: 6.0, 5: 5.0, 6: 4.0, 7: 3.0, 8: 5.0, 10: 2.0},
    )
    args.update(over)
    return card_outcomes(**args)


def group(doc, decision):
    return next(g for g in doc["groups"] if g["decision"] == decision)


def test_card_outcomes_are_grouped_by_swipe():
    doc = outcomes()

    assert [g["decision"] for g in doc["groups"]] == [
        "superlike",
        "accept",
        "reject",
        "skip",
        "start_pref",
    ]
    accepted = group(doc, "accept")
    assert accepted["label"] == "Accepted"
    assert [(c["name"], c["projected"], c["actual"]) for c in accepted["cards"]] == [
        ("Dan", 6.0, 12),
        ("Eve", 5.0, 2),
    ]
    assert (accepted["actual"], accepted["projected"], accepted["average"]) == (14, 11.0, 7.0)
    assert group(doc, "reject")["cards"][0]["name"] == "Fay"
    assert group(doc, "skip")["average"] == 1.0
    assert group(doc, "accept")["cite"] == "cards:accept"


def test_a_card_never_swiped_is_its_own_group():
    doc = outcomes(swipes=SWIPES[:2])

    assert [c["name"] for c in group(doc, "none")["cards"]] == ["Fay", "Gus", "Hal", "Ian"]
    assert group(doc, "none")["label"] == "Not swiped"


def test_no_cards_means_no_groups():
    assert outcomes(cards=[])["groups"] == []


def test_curated_cards_are_compared_with_codes_top_eight_from_the_shadow_log():
    shadow = [
        {"player_id": 4, "curated_rank": 1, "code_rank": 2},
        {"player_id": 6, "curated_rank": 2, "code_rank": None},
        {"player_id": 10, "curated_rank": 3, "code_rank": None},  # a bench card, owned
        {"player_id": 5, "curated_rank": None, "code_rank": 1},
        {"player_id": 9, "curated_rank": None, "code_rank": 3},
        {"player_id": 1, "curated_rank": None, "code_rank": None},  # owned, not a card
    ]

    doc = curation_comparison(
        shadow_rows=shadow,
        bench_ids={10},
        points=POINTS,
        names={4: "Dan", 5: "Eve", 6: "Fay", 9: "Joe", 10: "Ian"},
    )

    assert doc["available"] is True
    assert [(p["name"], p["actual"]) for p in doc["curated"]["players"]] == [
        ("Dan", 12),
        ("Fay", 9),
    ]
    assert (doc["curated"]["actual"], doc["curated"]["average"]) == (21, 10.5)
    assert [p["name"] for p in doc["code"]["players"]] == ["Eve", "Dan", "Joe"]
    assert (doc["code"]["actual"], doc["code"]["average"]) == (14, 4.7)
    assert doc["both"] == 1
    assert doc["cite"] == "curation"


def test_the_comparison_is_unavailable_when_code_picked_the_cards():
    shadow = [{"player_id": 5, "curated_rank": None, "code_rank": 1}]

    doc = curation_comparison(shadow_rows=shadow, bench_ids=set(), points=POINTS, names={})

    assert doc["available"] is False
    assert "picked by code" in doc["reason"]


def test_the_comparison_is_unavailable_without_a_shadow_log_for_the_run():
    doc = curation_comparison(shadow_rows=[], bench_ids=set(), points=POINTS, names={})

    assert doc["available"] is False
    assert "shadow log" in doc["reason"]


EXPERTS = {
    "researched": True,
    "notice": None,
    "views": [
        {
            "expert": "Ann Pundit",
            "publisher": "Site A",
            "link": "https://a.example/gw13",
            "date": "2026-11-12",
            "picks": [{"player_id": 4, "name": "Dan", "reasons": [], "supported": ["form"]}],
        },
        {
            "expert": "Bo Scout",
            "publisher": "Site B",
            "link": "https://b.example/gw13",
            "date": "2026-11-11",
            "picks": [{"player_id": 4, "name": "Dan", "reasons": [], "supported": ["minutes"]}],
        },
    ],
    "dropped": [
        {
            "expert": "Ann Pundit",
            "publisher": "Site A",
            "link": "https://a.example/gw13",
            "date": "2026-11-12",
            "player_id": 6,
            "name": "Fay",
            "reasons": [],
            "why": "Data contradicts it.",
        },
        {
            "expert": "Ann Pundit",
            "publisher": "Site A",
            "link": "https://a.example/gw13",
            "date": "2026-11-12",
            "player_id": None,
            "name": "Nobody",
            "reasons": [],
            "why": "The name given is not one player in the FPL data.",
        },
    ],
    "skipped": [],
}


def test_each_expert_pick_is_scored_kept_or_dropped():
    picks = expert_picks(gameweek=13, experts=EXPERTS, points=POINTS)

    assert [(p["expert"], p["name"], p["kept"], p["actual"]) for p in picks] == [
        ("Ann Pundit", "Dan", True, 12),
        ("Bo Scout", "Dan", True, 12),
        ("Ann Pundit", "Fay", False, 9),
        ("Ann Pundit", "Nobody", False, None),
    ]
    assert all(p["gameweek"] == 13 for p in picks)
    assert picks[2]["why"] == "Data contradicts it."


def test_no_research_means_no_picks():
    assert expert_picks(gameweek=13, experts=None, points=POINTS) == []


def test_each_experts_season_record_covers_kept_and_dropped_picks():
    this_week = expert_picks(gameweek=13, experts=EXPERTS, points=POINTS)
    earlier = [
        {
            "gameweek": 12,
            "expert": "ann pundit",
            "publisher": "Site A",
            "player_id": 9,
            "name": "Joe",
            "kept": False,
            "actual": 0,
        },
        {
            "gameweek": 12,
            "expert": "Ann  Pundit",
            "publisher": "Site A",
            "player_id": 8,
            "name": "Hal",
            "kept": True,
            "actual": 6,
        },
    ]

    records = expert_records([*earlier, *this_week])

    ann = next(r for r in records if r["expert"] == "Ann Pundit")
    assert ann["gameweeks"] == [12, 13]
    assert ann["kept"] == {"picks": 2, "actual": 18, "average": 9.0, "unscored": 0}
    # The unidentified pick is counted but cannot be scored.
    assert ann["dropped"] == {"picks": 3, "actual": 9, "average": 4.5, "unscored": 1}
    bo = next(r for r in records if r["expert"] == "Bo Scout")
    assert bo["kept"]["picks"] == 1 and bo["dropped"]["picks"] == 0
    assert bo["dropped"]["average"] is None
    # Records are listed by name: they are shown, never ranked into weights (spec T4).
    assert [r["expert"] for r in records] == ["Ann Pundit", "Bo Scout"]
    assert not any("weight" in key for r in records for key in r)


def test_review_rows_cite_card_groups_the_comparison_and_expert_picks():
    doc = {
        "actual_points": 50,
        "projected_points": None,
        "cards": {
            "groups": outcomes()["groups"],
            "comparison": {
                "available": True,
                "cite": "curation",
                "curated": {"players": [], "actual": 21, "average": 10.5},
                "code": {"players": [], "actual": 14, "average": 4.7},
                "both": 1,
            },
        },
        "experts": {"picks": expert_picks(gameweek=13, experts=EXPERTS, points=POINTS)},
    }

    rows = {row["id"]: row for row in review_rows(doc)}

    assert rows["cards:accept"]["text"] == (
        "The 2 Accepted cards scored 14 points against 11.0 projected."
    )
    assert rows["cards:accept"]["kind"] == "well"
    assert rows["cards:reject"]["kind"] == "wrong"  # a Rejected card beat its projection
    assert rows["curation"]["text"] == (
        "Curated cards averaged 10.5 points against 4.7 for code's top 8."
    )
    assert rows["curation"]["kind"] == "well"
    assert rows["experts"]["text"] == (
        "Kept expert picks averaged 12.0 points and dropped ones 9.0."
    )


def test_expert_track_records_never_weight_experts():
    """Spec T4: records are shown only. Backing counts experts, whatever their record."""
    from pathlib import Path

    import fpl_agent.shortlist as shortlist
    from fpl_agent.shortlist.experts import ExpertViews

    views = ExpertViews(True, None, EXPERTS["views"])
    poor = expert_records(
        [
            {
                "gameweek": 12,
                "expert": "Ann Pundit",
                "publisher": "Site A",
                "player_id": 9,
                "name": "Joe",
                "kept": True,
                "actual": 0,
            }
        ]
        * 5
    )
    assert poor[0]["kept"]["average"] == 0.0

    assert views.backing()[4].count == 2
    # Nothing that chooses cards reads the Retrospective or its records.
    package = Path(shortlist.__file__).parent
    for source in package.glob("*.py"):
        text = source.read_text()
        assert "retro" not in text and "expert_records" not in text, source.name
