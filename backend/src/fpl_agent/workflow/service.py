"""The workflow as the app and the CLI use it: real defaults, one Run at a time.

Defaults: the Snapshot comes from the FPL API; the owner's team (selling prices, bank, free
transfers) from `team.json` in the data dir until a signed-in reader exists; LLM calls go to
Claude Code, then Codex (ADR 0002), unless `llm.json` in the data dir says otherwise.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fpl_agent.llm.backends import Backend, ClaudeCodeBackend, CodexBackend
from fpl_agent.llm.config import config_from_dict
from fpl_agent.llm.router import Router
from fpl_agent.plan import PlanRules, Team
from fpl_agent.plan.cli import load_team
from fpl_agent.retro import RETRO_NODE
from fpl_agent.snapshot import Snapshot, SnapshotStore
from fpl_agent.workflow.explain import NODE as EXPLAIN_NODE
from fpl_agent.workflow.graph import (
    RecommendationWorkflow,
    SnapshotSource,
    TeamSource,
    live_snapshot,
    new_run_id,
)
from fpl_agent.workflow.interpret import NODE as INTERPRET_NODE
from fpl_agent.workflow.preferences import PRESETS, Preferences, merge_rules, to_plan_rules
from fpl_agent.workflow.store import AgentStore, Run

DEFAULT_CHAIN = [{"provider": "claude"}, {"provider": "codex"}]
DEFAULT_LLM_CONFIG: dict[str, Any] = {
    "nodes": {
        INTERPRET_NODE: DEFAULT_CHAIN,
        EXPLAIN_NODE: DEFAULT_CHAIN,
        RETRO_NODE: DEFAULT_CHAIN,
    },
    "call_cap": 12,
    "retry_cap": 3,
}


class RunInProgress(Exception):
    pass


class InvalidPreferences(ValueError):
    pass


def default_router_factory(data_dir: Path) -> Callable[[], Router]:
    path = data_dir / "llm.json"
    raw = json.loads(path.read_text()) if path.exists() else DEFAULT_LLM_CONFIG
    raw.setdefault("nodes", {}).setdefault(RETRO_NODE, DEFAULT_CHAIN)
    config = config_from_dict(raw)
    backends: dict[str, Backend] = {"claude": ClaudeCodeBackend(), "codex": CodexBackend()}
    return lambda: Router(backends, config)


def team_file(path: Path) -> TeamSource:
    def fetch(_snap: Snapshot) -> Team:
        if not path.exists():
            raise FileNotFoundError(
                f"no team file at {path}: save your bank, free transfers and players "
                "with selling prices there"
            )
        return load_team(path)

    return fetch


class WorkflowService:
    def __init__(
        self,
        data_dir: Path,
        *,
        fetch_snapshot: SnapshotSource | None = None,
        fetch_team: TeamSource | None = None,
        router_factory: Callable[[], Router] | None = None,
        background: bool = True,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.store = AgentStore(self.data_dir / "agent.db")
        self.snapshots = SnapshotStore(self.data_dir)
        self.router_factory = router_factory or default_router_factory(self.data_dir)
        self.workflow = RecommendationWorkflow(
            store=self.store,
            snapshots=self.snapshots,
            fetch_snapshot=fetch_snapshot or live_snapshot(),
            fetch_team=fetch_team or team_file(self.data_dir / "team.json"),
            router_factory=self.router_factory,
        )
        self._background = background
        self._lock = threading.Lock()
        self._active: str | None = None

    # ---- Preferences --------------------------------------------------------------------

    def preferences(self) -> dict[str, Any]:
        return {
            "preferences": self.store.load_preferences().model_dump(mode="json"),
            "presets": [p.model_dump() for p in PRESETS.values()],
        }

    def save_preferences(self, prefs: Preferences) -> dict[str, Any]:
        snap = self.snapshots.latest()
        if snap is not None:
            known = {p["id"] for p in snap.bootstrap["elements"]}
            positions = {t["id"] for t in snap.bootstrap["element_types"]}
            unknown = [b.player_id for b in prefs.conviction_bets if b.player_id not in known]
            if unknown:
                raise InvalidPreferences(f"players not in the latest FPL data: {unknown}")
            bad = [f.position for f in prefs.formation if f.position not in positions]
            if bad:
                raise InvalidPreferences(f"unknown positions: {bad}")
        self.store.save_preferences(prefs)
        return self.preferences()

    def options(self) -> dict[str, Any]:
        """Positions and players from the latest Snapshot, for the Preferences pickers."""
        snap = self.snapshots.latest()
        if snap is None:
            return {"gameweek": None, "positions": [], "players": []}
        boot = snap.bootstrap
        teams = {t["id"]: t["short_name"] for t in boot["teams"]}
        return {
            "gameweek": snap.gameweek,
            "positions": [
                {
                    "id": t["id"],
                    "name": t["singular_name"],
                    "short": t["singular_name_short"],
                    "min_play": t["squad_min_play"],
                    "max_play": t["squad_max_play"],
                }
                for t in sorted(boot["element_types"], key=lambda t: t["id"])
            ],
            "players": sorted(
                (
                    {
                        "id": p["id"],
                        "name": p["web_name"],
                        "team": teams.get(p["team"], ""),
                        "position": p["element_type"],
                    }
                    for p in boot["elements"]
                ),
                key=lambda p: (str(p["name"]).lower(), p["id"]),
            ),
        }

    def current_rules(self) -> PlanRules:
        """The solver rules for the latest Snapshot's Gameweek, for the review's Plan: those of
        the latest finished Run for that Gameweek, else the saved Preferences without the
        strategy text (presets and explicit settings only)."""
        snap = self.snapshots.latest()
        run = self.store.latest_run()
        gw = snap.gameweek if snap else None
        if run is not None and run.status == "done" and run.rules and run.gameweek == gw:
            return to_plan_rules(run.rules)
        if gw is None:
            return PlanRules()
        return to_plan_rules(merge_rules(self.store.load_preferences(), {}, gw))

    def fallbacks_used(self) -> list[str]:
        """What the review's Plan had to fall back on, for the Approve screen's warnings: the
        latest Run's notices, or why its rules could not be used."""
        snap = self.snapshots.latest()
        if snap is None:
            return []
        run = self.store.latest_run()
        if run is None or run.gameweek not in (None, snap.gameweek):
            if self.store.load_preferences().strategy.strip():
                return [
                    "your strategy text has not been interpreted for this Gameweek yet; this "
                    "Plan uses your presets and settings only"
                ]
            return []
        if run.status == "failed" and run.failure:
            return [
                f"the latest Run failed at the {run.failure['stage']} step "
                f"({run.failure['message']}); this Plan uses your presets and settings only"
            ]
        return list(run.notices) if run.status == "done" else []

    # ---- Runs ---------------------------------------------------------------------------

    def start_run(self, *, rules_override: dict[str, Any] | None = None) -> str:
        with self._lock:
            if self._active is not None:
                raise RunInProgress(self._active)
            run_id = self._active = new_run_id()
        if self._background:
            threading.Thread(target=self._run, args=(run_id, rules_override), daemon=True).start()
        else:
            self._run(run_id, rules_override)
        return run_id

    def _run(self, run_id: str, rules_override: dict[str, Any] | None = None) -> None:
        try:
            self.workflow.run(run_id, rules_override=rules_override)
        finally:
            with self._lock:
                self._active = None

    def resume_unfinished(self) -> None:
        """After a restart, finish any Run that was cut off part-way (one Run at a time)."""
        pending = self.store.unfinished_runs()
        with self._lock:
            if not pending or self._active is not None:
                return
            self._active = pending[0]

        def work() -> None:
            try:
                for run_id in pending:
                    self.workflow.resume(run_id)
            finally:
                with self._lock:
                    self._active = None

        if self._background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        run = self.store.get_run(run_id)
        if run is None and run_id == self._active:
            return {"run_id": run_id, "status": "running"}
        return None if run is None else run.to_dict()

    def latest_run(self) -> dict[str, Any] | None:
        run: Run | None = self.store.latest_run()
        return None if run is None else run.to_dict()
