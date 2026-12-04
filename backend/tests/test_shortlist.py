from __future__ import annotations

from fpl_agent.llm.grounding import check_grounding
from fpl_agent.shortlist import Reaction, apply_reactions, build_shortlist
from fpl_agent.workflow.preferences import Preferences
from plan_helpers import team
from workflow.wf_support import league_snapshot


def test_shortlist_cards_are_limited_per_position_and_grounded() -> None:
    snap = league_snapshot()

    cards = build_shortlist(snap, team())

    assert len(cards) <= 22
    transfers = [c for c in cards if c["category"] == "transfer"]
    assert {c["player_id"] for c in transfers}.isdisjoint({p.player_id for p in team().players})
    assert all(c["reason"] for c in cards)
    assert all(c["price"] > 0 and c["form"] >= 0 and "fixtures" in c for c in cards)
    assert all(not check_grounding(c["reason"], snap, allowed_numbers=[c["form"]]) for c in cards)
    assert len([c for c in cards if c["category"] == "bench"]) == 4


def test_reactions_map_to_transfer_rules_and_owned_lock_preferences() -> None:
    snap = league_snapshot()
    ids = [p["id"] for p in snap.bootstrap["elements"]]
    owned = {p.player_id for p in team().players}
    targets = [pid for pid in ids if pid not in owned][:3]
    target, rejected, locked = targets
    owner = next(iter(owned))

    rules, prefs = apply_reactions(
        snap,
        team(),
        [
            Reaction(target, "accept"),
            Reaction(rejected, "reject"),
            Reaction(locked, "lock"),
            Reaction(owner, "lock"),
        ],
        Preferences(),
    )

    assert target in rules["accepted"]
    assert rejected in rules["bans"]
    assert locked in rules["locks"]
    assert any(b.player_id == owner and b.kind == "lock" for b in prefs.conviction_bets)


def test_bench_start_swipe_is_a_soft_plan_preference() -> None:
    snap = league_snapshot()
    owned = {p.player_id for p in team().players}
    player_id = next(iter(owned))
    rules, _ = apply_reactions(snap, team(), [Reaction(player_id, "start")], Preferences())

    assert rules["start_preferences"] == [player_id]
    assert rules["locks"] == []
    assert rules["bans"] == []


def test_ungrounded_or_failed_reasoner_uses_deterministic_fallback() -> None:
    snap = league_snapshot()
    fallback = build_shortlist(snap, team())[0]["reason"]

    ungrounded = build_shortlist(snap, team(), lambda _card: "form 99; amazing value.")[0]["reason"]
    failed = build_shortlist(snap, team(), lambda _card: 1 / 0)[0]["reason"]

    assert ungrounded == fallback
    assert failed == fallback
