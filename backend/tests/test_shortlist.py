from __future__ import annotations

from typing import Any

from fpl_agent.plan import project
from fpl_agent.shortlist import Reaction, apply_reactions, build_shortlist
from fpl_agent.shortlist.dataset import build_player_dataset
from fpl_agent.workflow.preferences import Preferences
from plan_helpers import MID, OWNED_IDS, team
from workflow.wf_support import league, league_snapshot


def shortlist(
    changes: dict[int, dict[str, Any]] | None = None, reasoner: Any = None, **kw: Any
) -> list[dict[str, Any]]:
    players = [dict(p, **(changes or {}).get(p["id"], {})) for p in league()]
    snap = league_snapshot(players)
    data = build_player_dataset(snap, team(), project(snap, 5), **kw)
    return build_shortlist(snap, data, reasoner)


def boosted(ids: list[int]) -> dict[int, dict[str, Any]]:
    """Make these players better than the owner's, each a little more than the one before."""
    return {pid: {"form": str(5 + i), "points_per_game": str(5 + i)} for i, pid in enumerate(ids)}


TARGETS = [12, 25, 36, 42, 55, 65, 72, 82, 85, 26]  # ten outfield players from clubs 1-8


def test_cards_are_the_top_eight_targets_by_gain_then_bench_players_at_most_ten() -> None:
    cards = shortlist(boosted(TARGETS))

    transfers = [c for c in cards if c["category"] == "transfer"]
    bench = [c for c in cards if c["category"] == "bench"]
    assert len(cards) <= 10
    assert len(transfers) == 8
    gains = [c["projected_gain"] for c in transfers]
    assert gains == sorted(gains, reverse=True) and all(g > 0 for g in gains)
    assert {c["player_id"] for c in transfers}.isdisjoint({p.player_id for p in team().players})
    assert cards[: len(transfers)] == transfers  # transfer targets first, then bench cards
    assert len(bench) == len(cards) - 8
    assert all(c["player_id"] in OWNED_IDS for c in bench)
    assert all(c["reason"] and "fixtures" in c and c["price"] > 0 for c in cards)


def test_every_card_is_labelled_picked_by_code() -> None:
    cards = shortlist(boosted(TARGETS))

    assert cards and all(c["label"] == "Picked by code" for c in cards)
    assert all(c["picked_by"] == "code" for c in cards)


def test_no_position_is_guaranteed_a_card() -> None:
    midfielders = [15, 16, 25, 26, 35, 36, 45, 46, 55]
    cards = shortlist(boosted(midfielders))

    assert {c["position"] for c in cards if c["category"] == "transfer"} == {MID}


def test_fewer_than_five_cards_are_shown_rather_than_padding() -> None:
    # Nobody beats the owner's players, so only the four bench players qualify.
    cards = shortlist()

    assert [c for c in cards if c["category"] == "transfer"] == []
    assert 0 < len(cards) < 5
    assert [c["player_id"] for c in shortlist(boosted([12])) if c["category"] == "transfer"] == [12]


def test_locked_players_never_appear_as_cards() -> None:
    bench = [c["player_id"] for c in shortlist() if c["category"] == "bench"]
    assert bench

    cards = shortlist(boosted(TARGETS), locks={TARGETS[-1], bench[0]})

    assert {TARGETS[-1], bench[0]}.isdisjoint({c["player_id"] for c in cards})


def test_unavailable_players_are_not_bench_cards() -> None:
    bench = [c["player_id"] for c in shortlist() if c["category"] == "bench"]

    cards = shortlist({bench[0]: {"status": "i"}})

    assert bench[0] not in {c["player_id"] for c in cards}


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
    fallback = shortlist(boosted(TARGETS))[0]["reason"]

    ungrounded = shortlist(boosted(TARGETS), lambda _card: "form 99; amazing value.")[0]["reason"]
    failed = shortlist(boosted(TARGETS), lambda _card: 1 / 0)[0]["reason"]

    assert ungrounded == fallback
    assert failed == fallback
