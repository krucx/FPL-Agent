"""Explain the Plan (LLM node 3 of 4, ADR 0001), through the grounding validator.

The LLM sees only facts deterministic code wrote out, and may only repeat their numbers. If it
fails, the cap is reached, or the validator rejects its answer twice, the Plan goes out with a
plain deterministic summary instead.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from fpl_agent.llm.grounding import check_grounding
from fpl_agent.llm.router import LlmUnavailable, Router
from fpl_agent.plan import Plan
from fpl_agent.plan.cli import render
from fpl_agent.snapshot import Snapshot

NODE = "explain_plan"
PROMPT_VERSION = "explain-v1"

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "maxLength": 1200},
        "risks": {"type": "array", "items": {"type": "string", "maxLength": 300}, "maxItems": 5},
    },
    "required": ["summary", "risks"],
    "additionalProperties": False,
}

SYSTEM = (
    "You explain a Fantasy Premier League Plan to its manager in plain English: what changes "
    "and why, then the risks. Use only the facts given; never add a player, club, fixture or "
    "number that is not in them. Keep the summary under 120 words and at most 3 risks. Write "
    "FPL terms in lower case (captain, bench, transfer, hit) except at the start of a sentence."
)

# Words the explanation may capitalise beyond Snapshot names.
TERMS = ("Hit", "Lock", "Locked", "Ban", "XI", "Captain", "Vice-captain", "Bench", "Transfer")


def deterministic_explanation(plan: Plan) -> dict[str, Any]:
    return {"summary": render(plan), "risks": list(plan.warnings), "source": "deterministic"}


def explain_plan(
    plan: Plan,
    snap: Snapshot,
    router: Router | None,
    *,
    prompt_version: str = PROMPT_VERSION,
    on_grounding_check: Callable[[], None] | None = None,
) -> tuple[dict[str, Any], str | None]:
    """The explanation, and a notice for the owner when the deterministic summary was used."""
    if router is None:
        if on_grounding_check:
            on_grounding_check()
        return deterministic_explanation(plan), _notice("the time budget for LLM calls ran out")
    facts = render(plan)
    allowed = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", facts)]
    try:
        res = router.call(
            NODE,
            f"Facts:\n{facts}",
            prompt_version=prompt_version,
            system=SYSTEM,
            schema=SCHEMA,
            on_grounding_check=on_grounding_check,
            validator=lambda data: check_grounding(
                data, snap, allowed_numbers=allowed, allowed_names=TERMS
            ),
        )
    except LlmUnavailable as e:
        return deterministic_explanation(plan), _notice(str(e))
    return {**res.data, "source": "llm"}, None


def _notice(reason: str) -> str:
    return f"The Plan explanation is a plain summary because the LLM could not be used ({reason})."
