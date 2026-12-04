from __future__ import annotations

from datetime import UTC, datetime

from fpl_agent.shortlist.store import list_swipes, save_swipes
from fpl_agent.workflow.store import AgentStore


def test_swipe_history_uses_the_shared_decision_contract(tmp_path) -> None:
    path = tmp_path / "agent.db"
    AgentStore(path)
    cards = [
        {"player_id": pid, "category": "bench" if pid >= 105 else "transfer"}
        for pid in range(101, 107)
    ]
    reactions = [
        {"player_id": 101, "kind": "accept"},
        {"player_id": 102, "kind": "reject"},
        {"player_id": 103, "kind": "skip"},
        {"player_id": 104, "kind": "lock"},
        {"player_id": 105, "kind": "start"},
        {"player_id": 106, "kind": "no_preference"},
    ]
    now = datetime(2026, 12, 4, 12, tzinfo=UTC)

    save_swipes(path, "run-1", 14, cards, reactions, now=now)
    save_swipes(path, "run-1", 14, cards, reactions, now=now)
    swipes = list_swipes(14, db_path=path)

    assert [(s.kind, s.decision) for s in swipes] == [
        ("transfer", "accept"),
        ("transfer", "reject"),
        ("transfer", "skip"),
        ("transfer", "superlike"),
        ("start", "start_pref"),
        ("start", "no_pref"),
    ]
    assert all(s.created_at == now.isoformat() for s in swipes)
    assert len(swipes) == 6


def test_saving_full_reaction_list_replaces_and_can_clear_review(tmp_path) -> None:
    path = tmp_path / "agent.db"
    AgentStore(path)
    cards = [{"player_id": 8, "category": "transfer"}]
    save_swipes(path, "run-2", 14, cards, [{"player_id": 8, "kind": "accept"}])
    save_swipes(path, "run-2", 14, cards, [{"player_id": 8, "kind": "reject"}])
    assert [(swipe.player_id, swipe.decision) for swipe in list_swipes(14, db_path=path)] == [
        (8, "reject")
    ]
    save_swipes(path, "run-2", 14, cards, [])
    assert list_swipes(14, db_path=path) == []
