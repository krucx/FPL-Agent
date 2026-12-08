"""Interpret preferences (LLM node 1 of 4, ADR 0001): strategy text into solver rules.

The LLM only maps the owner's words onto the optimiser's knobs. Its output is schema-validated
and grounded (any Lock or Ban must name a Snapshot player by id and name); invalid output is
rejected by the router. If interpretation fails, the last good interpretation plus the saved
presets are used and the owner is told.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from fpl_agent.llm.grounding import check_grounding
from fpl_agent.llm.prompts import load_prompt
from fpl_agent.llm.router import (
    TIME_BUDGET_NOTICE,
    LlmUnavailable,
    Router,
    SubscriptionSetupRequired,
)
from fpl_agent.snapshot import Snapshot
from fpl_agent.workflow.preferences import Preferences, Rules, merge_rules

NODE = "interpret_preferences"
PROMPT_NAME = "interpret"

_NULLABLE_NUMBER = {"type": ["number", "null"]}
_PLAYER_CLAIM = {
    "type": "object",
    "properties": {"player_id": {"type": "integer"}, "name": {"type": "string"}},
    "required": ["player_id", "name"],
    "additionalProperties": False,
}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "risk_aversion": {**_NULLABLE_NUMBER, "minimum": 0, "maximum": 3},
        "hit_margin": {**_NULLABLE_NUMBER, "minimum": 0, "maximum": 20},
        "max_hits": {"type": ["integer", "null"], "minimum": 0, "maximum": 5},
        "free_transfer_value": {**_NULLABLE_NUMBER, "minimum": 0, "maximum": 4},
        "formation": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "position": {"type": "integer"},
                    "min": {"type": "integer", "minimum": 0},
                    "max": {"type": "integer", "minimum": 0},
                },
                "required": ["position", "min", "max"],
                "additionalProperties": False,
            },
        },
        "locks": {"type": "array", "items": _PLAYER_CLAIM},
        "bans": {"type": "array", "items": _PLAYER_CLAIM},
    },
    "required": [
        "risk_aversion",
        "hit_margin",
        "max_hits",
        "free_transfer_value",
        "formation",
        "locks",
        "bans",
    ],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class LastGood:
    """The last interpretation that passed validation, with the text it came from."""

    output: Rules
    strategy: str
    at: str
    gameweek: int


@dataclass
class Interpretation:
    rules: Rules
    output: Rules | None  # the new LLM output to keep as the last good one, if any
    notices: list[str] = field(default_factory=list)
    setup_required: bool = False


def interpret_preferences(
    prefs: Preferences,
    snap: Snapshot,
    router: Router | None,
    *,
    last_good: LastGood | None,
    prompt_version: str | None = None,
) -> Interpretation:
    """Solver rules for this run; `router=None` means no LLM may be used (cap or time budget)."""
    text = prefs.strategy.strip()
    if not text:
        return Interpretation(merge_rules(prefs, {}, snap.gameweek), None)
    reason = TIME_BUDGET_NOTICE
    if router is not None:
        try:
            prompt = load_prompt(PROMPT_NAME, prompt_version)
            user_prompt, system_prompt = prompt.render(_prompt_values(text, snap))
            res = router.call(
                NODE,
                user_prompt,
                prompt_version=f"{prompt.name}-{prompt.version}",
                prompt_name=prompt.name,
                grounding_retry_template=prompt.grounding_retry_template,
                system=system_prompt,
                schema=SCHEMA,
                validator=lambda data: problems(data, snap),
            )
            output: Rules = res.data
            return Interpretation(merge_rules(prefs, output, snap.gameweek), output)
        except LlmUnavailable as e:
            result = _fallback(prefs, snap, last_good, str(e))
            result.setup_required = isinstance(e, SubscriptionSetupRequired)
            return result
    return _fallback(prefs, snap, last_good, reason)


def _fallback(
    prefs: Preferences, snap: Snapshot, last_good: LastGood | None, reason: str
) -> Interpretation:
    if last_good is None:
        output: Rules = {}
        used = "your saved presets and settings only"
    else:
        # Locks and Bans read from old text hold for the Gameweek they were read in only
        same_gw = last_good.gameweek == snap.gameweek
        output = {
            **last_good.output,
            "locks": last_good.output.get("locks", []) if same_gw else [],
            "bans": last_good.output.get("bans", []) if same_gw else [],
        }
        used = f"the rules last interpreted on {last_good.at} plus your saved presets"
    notice = f"Your strategy text could not be interpreted. This Plan uses {used}. {reason}"
    return Interpretation(merge_rules(prefs, output, snap.gameweek), None, [notice])


def problems(data: Any, snap: Snapshot) -> list[str]:
    """Why an interpretation is not usable: unknown players or positions, impossible bounds."""
    out = check_grounding({"locks": data["locks"], "bans": data["bans"]}, snap)
    positions = {t["id"] for t in snap.bootstrap["element_types"]}
    for b in data["formation"]:
        if b["position"] not in positions:
            out.append(f"position {b['position']} is not an FPL position id")
        if b["min"] > b["max"]:
            out.append(f"formation min {b['min']} exceeds max {b['max']}")
    both = {c["player_id"] for c in data["locks"]} & {c["player_id"] for c in data["bans"]}
    out.extend(f"player {p} is both Locked and Banned" for p in sorted(both))
    return out


def _prompt_values(text: str, snap: Snapshot) -> dict[str, str]:
    boot = snap.bootstrap
    positions = [{"id": t["id"], "name": t["singular_name"]} for t in boot.get("element_types", [])]
    words = set(re.findall(r"[\w'’-]+", text.lower()))
    teams = {t["id"]: t["short_name"] for t in boot["teams"]}
    named = [
        {"id": p["id"], "name": p["web_name"], "team": teams.get(p["team"], "")}
        for p in boot["elements"]
        if p["web_name"].lower() in words
    ]
    return {
        "strategy_text": text,
        "positions": json.dumps(positions),
        "named_players": json.dumps(named),
    }
