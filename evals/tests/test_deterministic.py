import pytest

from fpl_evals.deterministic import check_sources, preference_adherence, score_plan


def test_source_check_accepts_current_gameweek_snapshot_claim():
    snapshot = {"gameweek": 8, "captured_at": "2026-10-01T12:00:00Z", "facts": {"bank": 12}}
    assert (
        check_sources(
            [{"text": "£1.2m bank", "field": "bank", "value": 12, "gameweek": 8}], snapshot
        )
        == []
    )


@pytest.mark.parametrize(
    "claim,snapshot",
    [
        ({"field": "missing", "value": 3, "gameweek": 8}, {"gameweek": 8, "facts": {}}),
        ({"field": "bank", "value": 12, "gameweek": 7}, {"gameweek": 8, "facts": {"bank": 12}}),
        ({"field": "bank", "value": 9, "gameweek": 8}, {"gameweek": 8, "facts": {"bank": 12}}),
    ],
)
def test_source_check_flags_missing_wrong_gameweek_and_wrong_value(claim, snapshot):
    assert check_sources([claim], snapshot)


def test_point_breakdown_compares_agent_owner_and_two_baselines():
    points = {1: 8, 2: 2, 3: 5, 4: 1}
    result = score_plan(
        plan={
            "starting_xi": [1, 2],
            "captain": 1,
            "bench": [3, 4],
            "hit_cost": 4,
            "transfers": [{"in_id": 1, "out_id": 4}],
        },
        actual_points=points,
        availability={pid: 90 for pid in points},
        owner_plan={"starting_xi": [2, 3], "captain": 3, "bench": [1, 4]},
        template_plan={"starting_xi": [1, 3], "captain": 1, "bench": [2, 4]},
        transfer_plan={
            "starting_xi": [1, 2],
            "captain": 1,
            "bench": [3, 4],
            "transfers": [{"in_id": 1, "out_id": 4}],
        },
    )
    assert result["agent_points"] == 14
    assert result["owner_points"] == 12
    assert result["keep_team_points"] == 18
    assert result["template_points"] == 21
    assert result["effects"]["captain"] == 8
    assert result["effects"]["hits"] == -4
    assert result["effects"]["transfers"] == 7


def test_preference_adherence_detects_lock_ban_and_hit_violations():
    preferences = {"locks": [1], "bans": [3], "max_hits": 0}
    assert preference_adherence({"starting_xi": [1, 2], "hits": 0}, preferences) == 1
    assert preference_adherence({"starting_xi": [2, 3], "hits": 1}, preferences) == 0
