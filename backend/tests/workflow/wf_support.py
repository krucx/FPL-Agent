"""Shared helpers for the workflow tests: a synthetic league with word names and a stub LLM."""

from __future__ import annotations

import json
import string
from typing import Any

from fpl_agent.llm.backends import BackendResult
from fpl_agent.llm.router import NodeConfig, ProviderChoice, Router, RouterConfig
from fpl_agent.snapshot import Snapshot
from plan_helpers import owned_players, snapshot, universe


class FakeBackend:
    """Scripted backend: each item is a BackendResult, an exception to raise, or a function
    called at that point in the Run that returns one of those."""

    def __init__(self, name: str, script: list[object]) -> None:
        self.name = name
        self.script = list(script)
        self.prompts: list[str] = []

    def complete(
        self,
        prompt: str,
        *,
        system: str | None,
        schema: dict[str, object] | None,
        model: str | None,
    ) -> BackendResult:
        self.prompts.append(prompt)
        item = self.script.pop(0)
        if callable(item):
            item = item()
        if isinstance(item, Exception):
            raise item
        assert isinstance(item, BackendResult)
        return item


def word_name(pid: int) -> str:
    """Names without digits, so grounding treats them as names (P67 would read as a number)."""
    a, b = divmod(pid, 26)
    return "K" + string.ascii_lowercase[a % 26] + string.ascii_lowercase[b] + "son"


def league() -> list[dict[str, Any]]:
    return [dict(p, web_name=word_name(p["id"]), total_points=0) for p in owned_players(universe())]


# Non-owned players who beat the owner's (ppg 5 against 4), so code picks transfer cards.
TARGET_IDS = (25, 36, 42, 68)


def league_with_targets() -> list[dict[str, Any]]:
    return [
        dict(p, form="5.0", points_per_game="5.0") if p["id"] in TARGET_IDS else p for p in league()
    ]


def league_snapshot(players: list[dict[str, Any]] | None = None) -> Snapshot:
    return snapshot(players if players is not None else league())


def reply(data: Any) -> BackendResult:
    return BackendResult(json.dumps(data) if not isinstance(data, str) else data)


NO_OPINION: dict[str, Any] = {
    "risk_aversion": None,
    "hit_margin": None,
    "max_hits": None,
    "free_transfer_value": None,
    "formation": [],
    "locks": [],
    "bans": [],
}

GOOD_EXPLANATION = {
    "summary": "Keep the squad as it is and roll the free transfer.",
    "risks": ["Rotation could cost minutes."],
}


def router_factory(script: list[object], *, call_cap: int = 12, retry_cap: int = 3) -> Any:
    """A factory that gives each run a fresh Router over one scripted backend."""
    backend = FakeBackend("stub", script)
    cfg = RouterConfig(
        {
            n: NodeConfig((ProviderChoice("stub"),))
            for n in ("interpret_preferences", "explain_plan")
        },
        call_cap=call_cap,
        retry_cap=retry_cap,
    )

    def make() -> Router:
        return Router({"stub": backend}, cfg)

    make.backend = backend  # type: ignore[attr-defined]
    return make
