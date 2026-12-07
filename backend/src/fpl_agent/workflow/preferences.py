"""The owner's Preferences, the presets, and the solver rules they turn into.

Solver rules are a plain JSON-able dict (so they can sit in a checkpoint and in the run record)
that `to_plan_rules` turns into the optimiser's `PlanRules`. Precedence, lowest first: the
optimiser's defaults, saved presets, the interpreted strategy text, then the owner's explicit
settings (Hit policy, formation, Conviction bets), which always win.
"""

from __future__ import annotations

from dataclasses import fields
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fpl_agent.plan import PlanRules

Rules = dict[str, Any]


class ConvictionBet(BaseModel):
    """A Lock or Ban the owner sets, optionally until a given Gameweek (inclusive)."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    player_id: int
    kind: Literal["lock", "ban"]
    until_gw: int | None = Field(default=None, ge=1)

    def active(self, gameweek: int) -> bool:
        return self.until_gw is None or gameweek <= self.until_gw


class FormationBound(BaseModel):
    """How many players of one position (FPL element type id) may start."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    position: int
    min: int = Field(ge=0)
    max: int = Field(ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> FormationBound:
        if self.min > self.max:
            raise ValueError("min must not exceed max")
        return self


class HitPolicy(BaseModel):
    """Unset fields leave the choice to presets and strategy, then to the optimiser default."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    margin: float | None = Field(default=None, ge=0, le=20)
    max_hits: int | None = Field(default=None, ge=0, le=5)


class Preferences(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    strategy: str = Field(default="", max_length=2000)
    presets: tuple[str, ...] = ()
    conviction_bets: tuple[ConvictionBet, ...] = ()
    formation: tuple[FormationBound, ...] = ()
    hit_policy: HitPolicy = HitPolicy()
    horizon: int = Field(default=PlanRules.horizon, ge=1, le=10)
    auto_apply_unapproved: bool = False

    @model_validator(mode="after")
    def _known_presets(self) -> Preferences:
        unknown = [p for p in self.presets if p not in PRESETS]
        if unknown:
            raise ValueError(f"unknown presets: {unknown}")
        ids = [b.player_id for b in self.conviction_bets]
        if len(ids) != len(set(ids)):
            raise ValueError("a player can have only one Conviction bet")
        return self


class Preset(BaseModel):
    model_config = ConfigDict(frozen=True)
    key: str
    label: str
    description: str
    rules: dict[str, float | int]


PRESETS: dict[str, Preset] = {
    p.key: p
    for p in (
        Preset(
            key="safe",
            label="Play it safe",
            description="Discount doubtful players more heavily.",
            rules={"risk_aversion": 1.0},
        ),
        Preset(
            key="bank_transfers",
            label="Save free transfers",
            description="Only use a free transfer for a clear gain; otherwise bank it.",
            rules={"free_transfer_value": 2.0},
        ),
        Preset(
            key="aggressive_hits",
            label="Aggressive Hits",
            description="Allow up to two Hits when the gain beats the cost by a smaller margin.",
            rules={"hit_margin": 1.0, "max_hits": 2},
        ),
    )
}

# Extra Hit margin when the projection rests on few matches (#135): the most extra points a Hit
# must clear before any Gameweek is played; it falls with `prior_weight(finished Gameweeks)`, so it
# is 5/6 of this after one Gameweek and about half after five. It adds to the margin in force
# (default or the owner's explicit one, which stays a floor); a preset or a strategy that sets its
# own margin, such as Aggressive Hits, replaces it. `max_hits` is never touched. Chosen by the
# paired replay (see docs/evals/round-4-hits.md).
HIT_EVIDENCE_MARGIN = 6.0
# The owner-visible switch (AgentStore setting) and its default, set by the paired replay (#135).
HIT_EVIDENCE_SETTING = "hit_evidence_margin"
HIT_EVIDENCE_DEFAULT_ON = True

KNOBS = ("risk_aversion", "hit_margin", "max_hits", "free_transfer_value")


def base_rules(prefs: Preferences) -> Rules:
    d = PlanRules()
    rules: Rules = {k: getattr(d, k) for k in KNOBS}
    rules.update(
        hit_evidence_margin=HIT_EVIDENCE_MARGIN,
        horizon=prefs.horizon,
        formation={},
        locks=[],
        bans=[],
        accepted=[],
        start_preferences=[],
    )
    for key in prefs.presets:
        rules.update(PRESETS[key].rules)
        if "hit_margin" in PRESETS[key].rules:
            rules["hit_evidence_margin"] = 0.0  # the preset chose its own margin
    return rules


def merge_rules(prefs: Preferences, interpreted: Rules, gameweek: int) -> Rules:
    """Presets, then the interpreted strategy, then the owner's explicit settings."""
    rules = base_rules(prefs)
    for k in KNOBS:
        if interpreted.get(k) is not None:
            rules[k] = interpreted[k]
            if k == "hit_margin":
                rules["hit_evidence_margin"] = 0.0  # the strategy chose its own margin
    formation: dict[str, list[int]] = {
        str(b["position"]): [b["min"], b["max"]] for b in interpreted.get("formation", [])
    }
    for fb in prefs.formation:
        formation[str(fb.position)] = [fb.min, fb.max]
    rules["formation"] = formation
    if prefs.hit_policy.margin is not None:
        # The owner's margin is a floor: the extra may raise a Hit's bar above it, never below.
        rules["hit_margin"] = prefs.hit_policy.margin
    if prefs.hit_policy.max_hits is not None:
        rules["max_hits"] = prefs.hit_policy.max_hits

    bets = {b.player_id: b.kind for b in prefs.conviction_bets if b.active(gameweek)}
    locks = {c["player_id"] for c in interpreted.get("locks", [])} - bets.keys()
    bans = {c["player_id"] for c in interpreted.get("bans", [])} - bets.keys()
    locks |= {p for p, k in bets.items() if k == "lock"}
    bans |= {p for p, k in bets.items() if k == "ban"}
    rules["locks"], rules["bans"] = sorted(locks - bans), sorted(bans)
    return rules


def with_hit_evidence(rules: Rules, enabled: bool) -> Rules:
    """The rules with the evidence margin switched off when the owner's setting says so."""
    return rules if enabled else {**rules, "hit_evidence_margin": 0.0}


def to_plan_rules(rules: Rules) -> PlanRules:
    known = {f.name for f in fields(PlanRules)}
    return PlanRules(
        **{
            k: rules[k]
            for k in (*KNOBS, "horizon", "hit_evidence_margin")
            if k in known and k in rules
        },
        locks=frozenset(rules["locks"]),
        bans=frozenset(rules["bans"]),
        formation={int(p): (lo, hi) for p, (lo, hi) in rules["formation"].items()},
        accepted=frozenset(rules.get("accepted", [])),
        start_preferences=frozenset(rules.get("start_preferences", [])),
    )


class StrategyOverride(BaseModel):
    """A Gameweek-only Strategy: replaces these saved defaults for one Run, never Settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    strategy: str = Field(default="", max_length=2000)
    presets: tuple[str, ...] = ()
    horizon: int = Field(default=PlanRules.horizon, ge=1, le=10)

    @model_validator(mode="after")
    def _known_presets(self) -> StrategyOverride:
        unknown = [p for p in self.presets if p not in PRESETS]
        if unknown:
            raise ValueError(f"unknown presets: {unknown}")
        return self


def with_strategy(prefs: Preferences, override: dict[str, Any] | None) -> Preferences:
    """The saved Preferences with a Gameweek-only Strategy override applied, if any."""
    if override is None:
        return prefs
    return prefs.model_copy(update=StrategyOverride.model_validate(override).model_dump())
