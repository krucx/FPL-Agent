"""The extra Hit margin for few matches: where the owner's own choices win (#135)."""

from __future__ import annotations

from fpl_agent.workflow import HitPolicy, Preferences
from fpl_agent.workflow.preferences import (
    HIT_EVIDENCE_MARGIN,
    merge_rules,
    to_plan_rules,
    with_hit_evidence,
)

GW = 3


def evidence(prefs: Preferences, interpreted: dict | None = None) -> float:
    return to_plan_rules(merge_rules(prefs, interpreted or {}, GW)).hit_evidence_margin


def test_the_default_rules_carry_the_documented_evidence_margin() -> None:
    assert evidence(Preferences()) == HIT_EVIDENCE_MARGIN > 0


def test_an_explicit_owner_margin_stays_a_floor_and_the_extra_adds_to_it() -> None:
    rules = to_plan_rules(merge_rules(Preferences(hit_policy=HitPolicy(margin=1.5)), {}, GW))
    assert rules.hit_margin == 1.5 and rules.hit_evidence_margin == HIT_EVIDENCE_MARGIN


def test_an_explicit_max_hits_is_kept_and_the_extra_stays_within_it() -> None:
    rules = to_plan_rules(merge_rules(Preferences(hit_policy=HitPolicy(max_hits=0)), {}, GW))
    assert rules.max_hits == 0 and rules.hit_evidence_margin == HIT_EVIDENCE_MARGIN


def test_a_preset_that_sets_the_margin_wins_without_the_extra() -> None:
    rules = to_plan_rules(merge_rules(Preferences(presets=("aggressive_hits",)), {}, GW))
    assert rules.hit_margin == 1.0 and rules.max_hits == 2 and rules.hit_evidence_margin == 0.0


def test_a_margin_read_from_the_strategy_wins_without_the_extra() -> None:
    assert evidence(Preferences(strategy="bold"), {"hit_margin": 2.0}) == 0.0


def test_the_setting_off_removes_the_extra() -> None:
    rules = merge_rules(Preferences(), {}, GW)
    assert to_plan_rules(with_hit_evidence(rules, False)).hit_evidence_margin == 0.0
    assert to_plan_rules(with_hit_evidence(rules, True)).hit_evidence_margin == HIT_EVIDENCE_MARGIN
