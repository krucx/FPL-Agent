"""Interpreting Preferences into solver rules: schema, grounding, precedence and fallback."""

from __future__ import annotations

from typing import Any

from wf_support import NO_OPINION, league_snapshot, reply, router_factory, word_name

from fpl_agent.llm.backends import BackendError
from fpl_agent.workflow import ConvictionBet, FormationBound, HitPolicy, Preferences
from fpl_agent.workflow.interpret import LastGood, interpret_preferences
from fpl_agent.workflow.preferences import to_plan_rules
from plan_helpers import GW, MID

SNAP = league_snapshot()


def interpret(prefs: Preferences, script: list[object], last_good: LastGood | None = None) -> Any:
    make = router_factory(script)
    return interpret_preferences(prefs, SNAP, make(), last_good=last_good), make.backend


def test_strategy_text_becomes_solver_rules() -> None:
    out = {
        **NO_OPINION,
        "risk_aversion": 0.5,
        "max_hits": 0,
        "formation": [{"position": MID, "min": 4, "max": 5}],
        "locks": [{"player_id": 14, "name": word_name(14)}],
    }
    result, backend = interpret(
        Preferences(strategy=f"No hits, keep {word_name(14)}"), [reply(out)]
    )

    rules = to_plan_rules(result.rules)
    assert rules.risk_aversion == 0.5
    assert rules.max_hits == 0
    assert rules.formation == {MID: (4, 5)}
    assert rules.locks == frozenset({14})
    assert result.notices == []
    # the LLM was shown the player the text names, with his id
    assert f'"id": 14, "name": "{word_name(14)}"' in backend.prompts[0]


def test_output_that_breaks_the_schema_is_rejected_then_falls_back() -> None:
    bad = {**NO_OPINION, "risk_aversion": 99}  # above the schema's maximum
    result, _ = interpret(Preferences(strategy="be bold"), [reply(bad)] * 4)

    assert result.output is None
    assert to_plan_rules(result.rules).risk_aversion == 0.0
    assert len(result.notices) == 1 and "could not be interpreted" in result.notices[0]


def test_a_lock_on_a_player_not_in_the_snapshot_is_rejected() -> None:
    ghost = {**NO_OPINION, "locks": [{"player_id": 9999, "name": "Ghost"}]}
    result, backend = interpret(Preferences(strategy="lock Ghost"), [reply(ghost), reply(ghost)])

    assert result.output is None
    assert to_plan_rules(result.rules).locks == frozenset()
    assert "not grounded" in backend.prompts[1]  # the retry carried the validator's feedback


def test_failure_uses_last_good_rules_plus_saved_presets_and_tells_the_owner() -> None:
    last = LastGood(
        {**NO_OPINION, "risk_aversion": 0.7}, "old text", "2026-11-27T10:00:00+00:00", GW - 1
    )
    prefs = Preferences(strategy="new text", presets=("aggressive_hits",))

    result, _ = interpret(prefs, [BackendError("down")], last_good=last)

    rules = to_plan_rules(result.rules)
    assert rules.risk_aversion == 0.7  # last good interpretation
    assert (rules.hit_margin, rules.max_hits) == (1.0, 2)  # saved preset
    assert "2026-11-27" in result.notices[0]


def test_explicit_settings_beat_the_interpretation_and_presets() -> None:
    out = {
        **NO_OPINION,
        "max_hits": 3,
        "formation": [{"position": MID, "min": 2, "max": 3}],
        "bans": [{"player_id": 14, "name": word_name(14)}],
    }
    prefs = Preferences(
        strategy=f"take hits, sell {word_name(14)}",
        presets=("aggressive_hits",),
        hit_policy=HitPolicy(max_hits=0),
        formation=(FormationBound(position=MID, min=4, max=5),),
        conviction_bets=(ConvictionBet(player_id=14, kind="lock"),),
    )
    result, _ = interpret(prefs, [reply(out)])

    rules = to_plan_rules(result.rules)
    assert rules.max_hits == 0
    assert rules.formation == {MID: (4, 5)}
    assert 14 in rules.locks and 14 not in rules.bans


def test_expired_conviction_bets_are_ignored() -> None:
    prefs = Preferences(
        conviction_bets=(
            ConvictionBet(player_id=14, kind="lock", until_gw=GW - 1),
            ConvictionBet(player_id=24, kind="ban", until_gw=GW),
        )
    )
    result, backend = interpret(prefs, [])

    rules = to_plan_rules(result.rules)
    assert rules.locks == frozenset() and rules.bans == frozenset({24})
    assert backend.prompts == []  # no strategy text, no LLM call


def test_locks_read_from_old_text_do_not_outlive_their_gameweek() -> None:
    lock = {"player_id": 14, "name": word_name(14)}
    for gw, expected in ((GW, frozenset({14})), (GW - 1, frozenset())):
        last = LastGood({**NO_OPINION, "locks": [lock]}, "keep him", "2026-12-01T10:00:00", gw)
        result, _ = interpret(Preferences(strategy="keep him"), [BackendError("down")], last)
        assert to_plan_rules(result.rules).locks == expected
