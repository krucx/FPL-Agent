from __future__ import annotations

from support import fake, snap  # noqa: F401

from fpl_agent.llm.grounding import check_grounding
from fpl_agent.snapshot import Snapshot


def test_structured_output_matching_snapshot_is_accepted(snap: Snapshot) -> None:
    out = {"players": [{"player_id": 1, "name": "Raya", "price": 6.2, "team": "Arsenal"}]}
    assert check_grounding(out, snap) == []


def test_unknown_player_id_is_rejected(snap: Snapshot) -> None:
    problems = check_grounding({"player_id": 999, "name": "Haaland"}, snap)
    assert any("999" in p for p in problems)


def test_name_not_matching_the_id_is_rejected(snap: Snapshot) -> None:
    problems = check_grounding({"player_id": 1, "name": "Saliba"}, snap)
    assert any("Saliba" in p and "Raya" in p for p in problems)


def test_price_mismatch_is_rejected(snap: Snapshot) -> None:
    problems = check_grounding({"player_id": 1, "price": 7.5}, snap)
    assert any("price" in p for p in problems)


def test_other_fields_checked_against_snapshot(snap: Snapshot) -> None:
    assert (
        check_grounding({"player_id": 4, "form": 3.0, "total_points": 70, "status": "a"}, snap)
        == []
    )
    bad = check_grounding({"player_id": 4, "form": 9.9, "total_points": 71, "status": "i"}, snap)
    assert len(bad) == 3


def test_wrong_team_is_rejected(snap: Snapshot) -> None:
    assert check_grounding({"player_id": 1, "team": "Brentford"}, snap)


def test_text_naming_known_player_with_right_facts_is_accepted(snap: Snapshot) -> None:
    text = "Swap in Gabriel (£8.1m) for Meslier; Gameweek 14 looks kind."
    assert check_grounding({"explanation": text}, snap) == []


def test_text_naming_unknown_player_is_rejected(snap: Snapshot) -> None:
    problems = check_grounding({"explanation": "Bring in Haaland this week."}, snap)
    assert any("Haaland" in p for p in problems)


def test_text_with_wrong_price_is_rejected(snap: Snapshot) -> None:
    problems = check_grounding({"explanation": "Pick Raya at £5.0m."}, snap)
    assert any("5.0" in p for p in problems)


def test_text_number_allowed_when_supplied_by_code(snap: Snapshot) -> None:
    text = "The plan costs a 4 point hit."
    assert check_grounding({"s": text}, snap)
    assert check_grounding({"s": text}, snap, allowed_numbers=[4]) == []


def test_chip_names_come_from_the_snapshot(snap: Snapshot) -> None:
    assert check_grounding({"s": "Consider the wildcard."}, snap) == []


def test_extra_allowed_names(snap: Snapshot) -> None:
    text = "Captain pick is Raya, per the owner's Swipe."
    assert check_grounding({"s": text}, snap, allowed_names=["Swipe"]) == []


def test_nested_lists_are_walked(snap: Snapshot) -> None:
    out = {"shortlist": [{"reason": "Great run for Nobody-Known today", "player_id": 2}]}
    assert check_grounding(out, snap)
