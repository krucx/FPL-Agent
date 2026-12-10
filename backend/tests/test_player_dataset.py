"""The Player dataset and the Candidate pool (spec Q1, H1, A8)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from fpl_agent.fpl_client import FplResponse
from fpl_agent.plan import project
from fpl_agent.shortlist.dataset import ExpertBacking, PlayerDataset, build_player_dataset
from fpl_agent.snapshot import Snapshot
from fpl_agent.workflow.lessons import Lesson
from plan_helpers import GW, OWNED_IDS, team
from workflow.wf_support import league, league_snapshot

MINIMUM_COLUMNS = {
    # identity
    "player_id", "name", "club", "position", "price", "ownership_pct", "price_change_gw",
    # availability
    "status", "chance_of_playing", "has_news",
    # projection
    "proj_gw_1", "proj_total", "projected_gain", "replaces_id", "replaces_name",
    # recent form (one Gameweek column shown; every stat has five and a total)
    "points_1", "minutes_1", "starts_1", "xg_1", "xa_1", "goals_conceded_1", "xgc_1",
    "points_total", "minutes_total", "starts_total", "xg_total", "xa_total",
    "goals_conceded_total", "xgc_total",
    # fixtures
    "opponents_1", "home_away_1", "difficulty_1", "fixture_run_score",
    # club context
    "club_goals_for_5", "club_goals_against_5", "club_clean_sheet_rate_5",
    # Lessons and experts
    "lesson_factor", "lesson_note", "expert_count", "expert_summary", "expert_newest_date",
    # ownership
    "owned", "in_starting_xi",
    # the Candidate pool
    "in_pool", "excluded_reason",
}  # fmt: skip


def dataset(
    players: list[dict[str, Any]] | None = None,
    snap: Snapshot | None = None,
    **kw: Any,
) -> PlayerDataset:
    snap = snap or league_snapshot(players)
    return build_player_dataset(snap, kw.pop("team", team()), project(snap, 5), **kw)


def with_changes(changes: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    return [dict(p, **changes.get(p["id"], {})) for p in league()]


def test_one_row_per_player_with_owned_players_and_described_columns() -> None:
    data = dataset()
    rows = data.rows

    assert len(rows) == len(league())
    assert len({r["player_id"] for r in rows}) == len(rows)
    assert {r["player_id"] for r in rows if r["owned"]} == set(OWNED_IDS)
    names = [c.name for c in data.columns]
    assert MINIMUM_COLUMNS <= set(names)
    assert all(set(r) == set(names) for r in rows)
    assert all(c.description for c in data.columns)
    described = data.describe()
    assert all(name in described for name in names)
    assert f"GW{GW}" in described  # each Horizon column names its Gameweek
    assert data.row(31)["in_starting_xi"] in (True, False)
    assert data.row(12)["in_starting_xi"] is None


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"status": "i"}, "unavailable"),
        ({"status": "s"}, "unavailable"),
        ({"status": "u"}, "unavailable"),
        ({"status": "n"}, "unavailable"),
        ({"status": "d", "chance_of_playing_next_round": 50}, "doubtful"),
        ({"status": "d", "chance_of_playing_next_round": None}, "doubtful"),
        ({"now_cost": 46}, "unaffordable"),  # bank 0: dearer than any sold defender
    ],
)
def test_pool_excludes_unavailable_doubtful_and_unaffordable(
    change: dict[str, Any], reason: str
) -> None:
    row = dataset(with_changes({12: change})).row(12)

    assert row["in_pool"] is False
    assert row["excluded_reason"] == reason


def test_a_doubtful_player_with_at_least_75_percent_chance_stays_in_the_pool() -> None:
    row = dataset(with_changes({12: {"status": "d", "chance_of_playing_next_round": 75}})).row(12)

    assert row["in_pool"] is True and row["excluded_reason"] is None


def test_affordability_counts_the_bank_and_the_sale() -> None:
    expensive = with_changes({12: {"now_cost": 50}})

    assert dataset(expensive, team=team(bank=4)).row(12)["in_pool"] is False
    assert dataset(expensive, team=team(bank=5)).row(12)["in_pool"] is True


def test_a_fourth_player_from_one_club_is_excluded_after_the_sale() -> None:
    # The owner has three club 1 players (10, 11, 14) and no club 1 forward to sell.
    data = dataset()

    assert data.row(17)["position"] == "FWD" and data.row(17)["excluded_reason"] == "club_limit"
    # A club 1 defender can replace the club 1 defender, so the club stays at three.
    assert data.row(12)["in_pool"] is True and data.row(12)["replaces_id"] == 11


def test_owned_banned_rejected_and_locked_players_are_not_in_the_pool() -> None:
    data = dataset(bans={12}, rejected={13}, locks={15})

    assert data.row(11)["excluded_reason"] == "owned"
    assert data.row(12)["excluded_reason"] == "banned"
    assert data.row(13)["excluded_reason"] == "rejected"
    assert data.row(15)["excluded_reason"] == "locked"
    assert {r["player_id"] for r in data.pool()} == {
        r["player_id"] for r in data.rows if r["in_pool"]
    }


def test_a_target_is_out_when_every_owned_player_in_his_position_is_locked() -> None:
    row = dataset(locks={67, 77, 87}).row(68)  # the owner's three forwards

    assert row["in_pool"] is False and row["excluded_reason"] == "no_sale"


def test_projected_gain_is_over_the_best_replaceable_owned_player_in_the_position() -> None:
    snap = league_snapshot(with_changes({35: {"form": "9", "points_per_game": "9"}}))
    proj = project(snap, 5)
    data = build_player_dataset(snap, team(), proj, locks={14})

    row = data.row(35)
    owned_mids = [pid for pid in OWNED_IDS if pid in {14, 24, 34, 44, 54}]
    sellable = [pid for pid in owned_mids if pid != 14]  # a locked player is never sold
    weakest = min(sellable, key=lambda pid: (proj[pid].total, pid))
    assert row["position"] == "MID"
    assert row["replaces_id"] == weakest
    assert row["projected_gain"] == pytest.approx(proj[35].total - proj[weakest].total, abs=0.01)
    assert row["proj_total"] == pytest.approx(proj[35].total, abs=0.01)
    assert row["proj_gw_1"] == pytest.approx(proj[35].by_gameweek[GW], abs=0.01)


def test_fixture_columns_describe_each_horizon_gameweek() -> None:
    row = dataset().row(12)

    assert row["opponents_1"] == "C02"
    assert row["home_away_1"] == "H"
    assert row["difficulty_1"] == 3
    assert row["fixture_run_score"] == pytest.approx(3.0)


def finished_snapshot() -> Snapshot:
    """The league after two finished Gameweeks with live stats and final scores."""
    base = league_snapshot()
    boot = dict(base.bootstrap)
    boot["events"] = [
        dict(e, finished=e["id"] < GW, data_checked=e["id"] < GW) for e in boot["events"]
    ]
    played = [
        {
            "id": 900 + gw,
            "event": gw,
            "team_h": 1,
            "team_a": 2,
            "team_h_difficulty": 3,
            "team_a_difficulty": 3,
            "finished": True,
            "team_h_score": h,
            "team_a_score": a,
        }
        for gw, (h, a) in ((GW - 2, (2, 0)), (GW - 1, (1, 1)))
    ]

    def live(points: int, minutes: int, xg: str) -> FplResponse:
        stats = {
            "total_points": points,
            "minutes": minutes,
            "starts": 1 if minutes else 0,
            "expected_goals": xg,
            "expected_assists": "0.10",
            "goals_conceded": 0,
            "expected_goals_conceded": "0.50",
        }
        taken = datetime(2026, 12, 4, tzinfo=UTC)
        return FplResponse("live", taken, {"elements": [{"id": 12, "stats": stats}]})

    responses = {
        "/bootstrap-static/": FplResponse("/bootstrap-static/", base.taken_at, boot),
        "/fixtures/": FplResponse("/fixtures/", base.taken_at, base.fixtures + played),
        f"/event/{GW - 2}/live/": live(8, 90, "0.60"),
        f"/event/{GW - 1}/live/": live(2, 30, "0.05"),
    }
    return Snapshot(GW, base.taken_at, responses)


def test_recent_form_and_club_context_come_from_the_last_five_finished_gameweeks() -> None:
    row = dataset(snap=finished_snapshot()).row(12)

    assert (row["points_1"], row["minutes_1"], row["xg_1"]) == (2, 30, 0.05)  # newest first
    assert (row["points_2"], row["minutes_2"], row["xg_2"]) == (8, 90, 0.6)
    assert row["points_3"] is None
    assert row["points_total"] == 10 and row["starts_total"] == 2
    assert row["xg_total"] == pytest.approx(0.65)
    assert row["club_goals_for_5"] == 3 and row["club_goals_against_5"] == 1
    assert row["club_clean_sheet_rate_5"] == pytest.approx(0.5)


def test_lessons_and_expert_backing_are_columns() -> None:
    lesson = Lesson(
        id="c1-def",
        team=1,
        club="Club 1",
        positions=[2],
        factor=0.1,
        evidence_gws=4,
        projected=50.0,
        actual=60,
        expires_gw=GW + 3,
        note="Club 1 DEF +10%: above projection in 4 of the last 5 Gameweeks, xGC agrees",
    )
    backing = {12: ExpertBacking(count=2, summary="Nailed on; easy run.", newest_date="2026-12-08")}
    data = dataset(lessons=[lesson], experts=backing)

    row = data.row(12)
    assert row["lesson_factor"] == pytest.approx(1.1)
    assert "already in the numbers" in row["lesson_note"]
    assert (row["expert_count"], row["expert_summary"], row["expert_newest_date"]) == (
        2,
        "Nailed on; easy run.",
        "2026-12-08",
    )
    same_club = data.row(15)
    assert same_club["lesson_factor"] == 1.0 and same_club["lesson_note"] is None
    other = data.row(31)
    assert other["lesson_factor"] == 1.0 and other["lesson_note"] is None
    assert other["expert_count"] == 0 and other["expert_summary"] is None


def test_the_dataset_round_trips_through_its_saved_form() -> None:
    data = dataset()

    again = PlayerDataset.from_doc(data.to_doc())

    assert again == data
    assert again.to_doc()["columns"][0] == {
        "name": "player_id",
        "description": data.columns[0].description,
    }


def test_positions_and_clubs_use_fpl_names() -> None:
    data = dataset()

    assert [data.row(pid)["position"] for pid in (10, 11, 14, 17)] == ["GKP", "DEF", "MID", "FWD"]
    assert data.row(35)["club"] == "C03"
